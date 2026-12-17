"""Durable media jobs with isolated PostgreSQL and real Redis Streams."""

# ruff: noqa: F401, F811
import hashlib
import os
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest
from redis import Redis
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth.models import User
from app.auth.routes import now
from app.jobs import service, worker
from app.jobs.models import MediaJob
from app.jobs.staging import path_for
from app.media.models import MediaSource
from app.media.register import playable_for, register_source
from test_database import engine, seeded
from test_identity import client, connect, headers
from test_ingest import ADMIN, admin_login
from test_playback import files


@pytest.fixture
def transport(
    seeded: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[worker.Worker]:
    url = os.getenv("STREAMX_TEST_REDIS_URL")
    if not url:
        pytest.skip("Set STREAMX_TEST_REDIS_URL to isolated loopback Redis")
    assert urlsplit(url).hostname in {"127.0.0.1", "localhost", "::1"}
    prefix = "streamx:test:" + uuid4().hex
    monkeypatch.setattr(worker, "STREAM", prefix + ":jobs")
    monkeypatch.setattr(worker, "DEAD", prefix + ":dead")
    monkeypatch.setenv("STREAMX_JOB_ROOT", str(tmp_path / "jobs"))
    monkeypatch.setenv("STREAMX_MEDIA_ROOT", str(tmp_path / "media"))
    redis = Redis.from_url(url, decode_responses=True)
    consumer = worker.Worker(sessionmaker(seeded), redis)
    consumer.group()
    try:
        yield consumer
    finally:
        redis.delete(worker.STREAM, worker.DEAD)
        redis.close()


def staged(transport: worker.Worker, files: Path, title: str) -> UUID:
    identifier = uuid4()
    data = (files / "monsoon-demo.mp4").read_bytes()
    path_for(identifier).write_bytes(data)
    with transport.factory.begin() as db:
        actor = db.scalar(select(User.id).where(User.role == "admin"))
        if not actor:
            operator = User(
                email="processor@example.com",
                display_name="Test operator",
                password_hash="unused-test-credential",
                role="admin",
                status="active",
            )
            db.add(operator)
            db.flush()
            actor = operator.id
        db.add(
            MediaJob(
                id=identifier,
                actor_id=actor,
                playable_id=playable_for(db, title),
                backend="local",
                size=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                rights={
                    "rights_holder": "Test",
                    "license_type": "Synthetic",
                    "attribution": "",
                    "origin": "FFmpeg",
                },
                available_at=now(),
            )
        )
    return identifier


def state(transport: worker.Worker, identifier: UUID) -> tuple[str, int, UUID | None]:
    with transport.factory() as db:
        job = db.get(MediaJob, identifier)
        assert job
        return job.status, job.attempts, job.source_id


def test_execute_and_ack_duplicate(transport: worker.Worker, files: Path) -> None:
    identifier = staged(transport, files, "the-last-monsoon")
    transport.once()
    status, attempts, source = state(transport, identifier)
    assert status == "succeeded" and attempts == 1 and source
    assert not path_for(identifier).exists()
    transport.redis.xadd(worker.STREAM, {"job": str(identifier)})
    transport.once()
    assert state(transport, identifier) == ("succeeded", 1, source)
    pending: Any = transport.redis.xpending(worker.STREAM, worker.GROUP)
    assert pending["pending"] == 0


def test_recover_after_abandoned_claim(
    transport: worker.Worker,
    files: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    identifier = staged(transport, files, "ember-line")
    transport.dispatch()
    pending: Any = transport.redis.xreadgroup(
        worker.GROUP, transport.consumer, {worker.STREAM: ">"}, count=1
    )
    message = pending[0][1][0][0]
    assert service.claim(transport.factory, identifier)
    with transport.factory.begin() as db:
        job = db.get(MediaJob, identifier)
        assert job
        job.lease_until = now() - timedelta(seconds=1)
    transport.redis.xclaim(
        worker.STREAM,
        worker.GROUP,
        transport.consumer,
        0,
        [message],
        idle=int(service.LEASE.total_seconds() * 1000) + 100,
        justid=True,
    )
    recovering = worker.Worker(transport.factory, transport.redis)
    recovering.once()
    assert state(transport, identifier) == ("queued", 1, None)
    with transport.factory.begin() as db:
        job = db.get(MediaJob, identifier)
        assert job
        job.available_at = now()
    recovering.once()
    assert state(transport, identifier)[:2] == ("succeeded", 2)
    recorded: Any = transport.redis.xpending(worker.STREAM, worker.GROUP)
    assert recorded["pending"] == 0


def test_bounded_retries_dead_letter_and_manual_retry(
    transport: worker.Worker,
    files: Path,
    monkeypatch: pytest.MonkeyPatch,
    seeded: Engine,
    connect: None,
) -> None:
    identifier = staged(transport, files, "signal-beyond")
    real = register_source

    def fail(*args: Any, **kwargs: Any) -> UUID:
        raise OSError("test storage interruption")

    monkeypatch.setattr(service, "register_source", fail)
    for attempt in range(1, 4):
        transport.once()
        expected = "queued" if attempt < 3 else "dead"
        assert state(transport, identifier) == (expected, attempt, None)
        with transport.factory.begin() as db:
            job = db.get(MediaJob, identifier)
            assert job
            job.available_at = now()
    transport.dispatch()
    assert transport.redis.xlen(worker.DEAD) == 1
    assert path_for(identifier).exists()
    with client() as c:
        admin_login(c, seeded)
        url = f"{ADMIN}/jobs/{identifier}/retry"
        assert c.post(url, json={}).status_code == 403
        assert c.post(url, json={}, headers=headers(c)).json()["status"] == "queued"
    monkeypatch.setattr(service, "register_source", real)
    transport.once()
    assert state(transport, identifier)[:2] == ("succeeded", 1)


def test_cancellation_fences_publication(
    transport: worker.Worker,
    files: Path,
    monkeypatch: pytest.MonkeyPatch,
    seeded: Engine,
    connect: None,
) -> None:
    identifier = staged(transport, files, "crimson-metro")
    original = register_source
    with client() as c:
        admin_login(c, seeded)
        auth = headers(c)

        def cancel_after_validation(*args: Any, **kwargs: Any) -> UUID:
            source = original(*args, **kwargs)
            result = c.post(f"{ADMIN}/jobs/{identifier}/cancel", json={}, headers=auth)
            assert result.status_code == 200 and result.json()["status"] == "cancelled"
            return source

        monkeypatch.setattr(service, "register_source", cancel_after_validation)
        transport.once()
        assert state(transport, identifier) == ("cancelled", 1, None)
        assert not path_for(identifier).exists()
        with Session(seeded) as db:
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(MediaSource)
                    .where(MediaSource.playable_id == playable_for(db, "crimson-metro"))
                )
                == 0
            )


def test_redis_outage_preserves_dispatch(
    transport: worker.Worker,
    files: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from redis.exceptions import ConnectionError

    identifier = staged(transport, files, "paper-kingdom")
    xadd = transport.redis.xadd

    def unavailable(*args: Any, **kwargs: Any) -> str:
        raise ConnectionError("simulated Redis outage")

    monkeypatch.setattr(transport.redis, "xadd", unavailable)
    with pytest.raises(ConnectionError):
        transport.dispatch()
    assert state(transport, identifier) == ("queued", 0, None)
    with transport.factory() as db:
        job = db.get(MediaJob, identifier)
        assert job and job.notified_at is None
    monkeypatch.setattr(transport.redis, "xadd", xadd)
    transport.once()
    assert state(transport, identifier)[:2] == ("succeeded", 1)
