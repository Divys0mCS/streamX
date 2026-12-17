"""Real PostgreSQL and real bounded media delivery checks."""

# ruff: noqa: F811
import hashlib
import socket
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from uuid import UUID

import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from test_database import engine, seeded  # noqa: F401
from test_identity import address, client, headers, login, register

from app.auth.routes import now
from app.db.models import MediaAsset, Title
from app.media.demo import generate, origin
from app.media.models import MediaSource, PlaybackSession
from app.media.providers import DEMO_REF, capabilities, checked_remote
from app.media.register import (
    playable_for,
    provenance,
    register_official,
    register_source,
)
from app.media.storage import LocalStorage, byte_range
from app.main import create_app

BASE = "/api/v1/playback/sessions"


@pytest.fixture(scope="module")
def files(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("p15-specimens")
    generate(path)
    return path


@pytest.fixture
def setup(
    seeded: Engine, files: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[UUID, UUID, Path]:
    store = tmp_path / "media"
    monkeypatch.setenv("STREAMX_MEDIA_ROOT", str(store))
    monkeypatch.setenv("STREAMX_COOKIE_SECURE", "1")
    monkeypatch.setenv("STREAMX_ORIGINS", "https://localhost:3000")
    rights = provenance(
        "StreamX test", "Synthetic", "Generated test", "Synthetic generator"
    )
    with Session(seeded) as db:
        # Different tests can use the same persistent source and restore the
        # content-addressed file in their own temporary storage root.
        owner = playable_for(db, "the-last-monsoon")
        source = register_source(
            db, owner, "local_mp4", files / "monsoon-demo.mp4", rights
        )
        assert (
            register_source(db, owner, "local_mp4", files / "monsoon-demo.mp4", rights)
            == source
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(MediaAsset)
                .where(MediaAsset.playable_id == owner)
            )
            == 1
        )
        key = db.scalar(
            select(MediaAsset.storage_key).where(MediaAsset.playable_id == owner)
        )
        assert key
        file = store / key
        if not file.exists():
            from shutil import copyfile

            store.mkdir(exist_ok=True)
            copyfile(files / "monsoon-demo.mp4", file)
        db.commit()
    return owner, source, file


@pytest.fixture
def independent_origin(files: Path) -> Iterator[None]:
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 8175))
        server = uvicorn.Server(uvicorn.Config(origin(files), log_level="warning"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 4
            while not server.started:
                if monotonic() > deadline or not thread.is_alive():
                    raise RuntimeError("Demo origin did not start")
                sleep(0.02)
            yield
        finally:
            server.should_exit = True
            thread.join(5)


def authorize(c: TestClient, owner: UUID) -> dict[str, object]:
    email = address()
    assert register(c, email) == 202 and login(c, email) == 200
    response = c.post(BASE, json={"playable_id": str(owner)}, headers=headers(c))
    assert response.status_code == 201, response.text
    return dict(response.json())


def test_local_delivery_and_ownership(setup: tuple[UUID, UUID, Path]) -> None:
    owner, _, file = setup
    data = file.read_bytes()
    app = create_app()
    with TestClient(app, base_url="https://localhost") as a, client() as b:
        assert b.post(BASE, json={"playable_id": str(owner)}).status_code == 401
        session = authorize(a, owner)
        assert session["source_type"] == "local_mp4"
        url = f"{BASE}/{session['id']}"
        email = address()
        assert register(b, email) == 202 and login(b, email) == 200
        assert b.get(url + "/media").status_code == 404
        response = a.get(url + "/media")
        assert response.status_code == 200 and response.content == data
        assert response.headers["content-type"] == "video/mp4"
        assert response.headers["cache-control"] == "no-store"
        head = a.head(url + "/media")
        assert (
            head.status_code == 200
            and int(head.headers["content-length"]) == len(data)
            and not head.content
        )
        count: list[str] = []

        def counted(
            _a: object, _b: object, statement: str, _c: object, _d: object, _e: object
        ) -> None:
            count.append(statement)

        event.listen(app.state.database_engine, "before_cursor_execute", counted)
        try:
            ranged = a.get(url + "/media", headers={"Range": "bytes=5-19"})
        finally:
            event.remove(app.state.database_engine, "before_cursor_execute", counted)
        assert ranged.status_code == 206 and ranged.content == data[5:20]
        assert ranged.headers["content-range"] == f"bytes 5-19/{len(data)}"
        assert len(count) == 3
        assert app.state.database_engine.pool.checkedout() == 0
        assert (
            a.get(url + "/media", headers={"Range": "bytes=-31"}).content == data[-31:]
        )
        assert (
            a.get(url + "/media", headers={"Range": f"bytes={len(data) - 9}-"}).content
            == data[-9:]
        )
        for header in ("bytes=0-1,3-4", "bytes=-0", f"bytes={len(data)}-"):
            result = a.get(url + "/media", headers={"Range": header})
            assert (
                result.status_code == 416
                and result.headers["content-range"] == f"bytes */{len(data)}"
            )
        assert a.delete(url).status_code == 403
        assert a.delete(url, headers=headers(a)).status_code == 204
        assert a.get(url + "/media").status_code == 404


def test_expiry_logout_and_missing_file(
    seeded: Engine, setup: tuple[UUID, UUID, Path]
) -> None:
    owner, _, file = setup
    with client() as c:
        first = authorize(c, owner)
        url = f"{BASE}/{first['id']}"
        with Session(seeded) as db:
            stamp = now()
            db.execute(
                update(PlaybackSession)
                .where(PlaybackSession.id == UUID(str(first["id"])))
                .values(
                    created_at=stamp - timedelta(minutes=2),
                    expires_at=stamp - timedelta(minutes=1),
                )
            )
            db.commit()
        assert c.get(url).status_code == 404
        next_ = c.post(
            BASE, json={"playable_id": str(owner)}, headers=headers(c)
        ).json()
        url = f"{BASE}/{next_['id']}"
        file.unlink()
        assert c.get(url + "/media").status_code == 404
        assert (
            c.post("/api/v1/auth/logout", json={}, headers=headers(c)).status_code
            == 204
        )
        assert c.get(url + "/media").status_code == 401


def test_rights_visibility_and_ownership(
    seeded: Engine, setup: tuple[UUID, UUID, Path]
) -> None:
    owner, source, _ = setup
    try:
        with Session(seeded) as db:
            db.execute(
                update(Title)
                .where(Title.slug == "the-last-monsoon")
                .values(published=False)
            )
            db.commit()
        with client() as c:
            email = address()
            assert register(c, email) == 202 and login(c, email) == 200
            assert (
                c.post(
                    BASE, json={"playable_id": str(owner)}, headers=headers(c)
                ).status_code
                == 404
            )
        with Session(seeded) as db:
            db.execute(
                update(Title)
                .where(Title.slug == "the-last-monsoon")
                .values(published=True)
            )
            db.execute(
                update(MediaSource)
                .where(MediaSource.id == source)
                .values(rights="unverified")
            )
            db.commit()
        with client() as c:
            assert (
                c.get("/api/v1/catalogue/titles/the-last-monsoon").json()[
                    "playback_available"
                ]
                is False
            )
        with Session(seeded) as db:
            other = playable_for(db, "signal-beyond")
            with pytest.raises(IntegrityError):
                db.execute(
                    update(MediaSource)
                    .where(MediaSource.id == source)
                    .values(playable_id=other)
                )
            db.rollback()
    finally:
        with Session(seeded) as db:
            db.execute(
                update(Title)
                .where(Title.slug == "the-last-monsoon")
                .values(published=True)
            )
            db.execute(
                update(MediaSource)
                .where(MediaSource.id == source)
                .values(rights="authorized")
            )
            db.commit()


def test_remote_and_official_destinations(
    seeded: Engine,
    files: Path,
    independent_origin: None,
    setup: tuple[UUID, UUID, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STREAMX_DEMO_REMOTE", "1")
    rights = provenance("StreamX", "Synthetic", "Synthetic test", "Local generator")
    root = setup[2].parent
    before = set(root.iterdir())
    with Session(seeded) as db:
        owner = playable_for(db, "signal-beyond")
        source = register_source(
            db,
            owner,
            "remote_mp4",
            files / "signal-demo.mp4",
            rights,
            reference=DEMO_REF,
        )
        assert (
            register_source(
                db,
                owner,
                "remote_mp4",
                files / "signal-demo.mp4",
                rights,
                reference=DEMO_REF,
            )
            == source
        )
        assert db.get(MediaSource, source).asset_id is None  # type: ignore[union-attr]
        official_owner = playable_for(db, "ember-line")
        db.add(
            MediaSource(
                playable_id=official_owner,
                kind="official_link",
                provider="test-placeholder",
                external_ref="https://example.invalid/view",
                fingerprint=hashlib.sha256(b"official-test").hexdigest(),
                priority=0,
                enabled=True,
                rights="authorized",
                verified_at=now(),
                **rights,
            )
        )
        db.commit()
    monkeypatch.setenv("STREAMX_OFFICIAL_ORIGIN", "https://example.com")
    with Session(seeded) as db:
        first = register_official(
            db, official_owner, "https://example.com/watch/demo", rights, 1
        )
        assert (
            register_official(
                db, official_owner, "https://example.com/watch/demo", rights, 1
            )
            == first
        )
        db.commit()
    assert set(root.iterdir()) == before
    with client() as c:
        session = authorize(c, owner)
        assert (
            session["source_type"] == "remote_mp4" and session["reference"] == DEMO_REF
        )
        assert c.get(f"{BASE}/{session['id']}/media").status_code == 404
        official = c.get("/api/v1/catalogue/titles/ember-line").json()
        assert official["playback_available"] is False
        assert official["official_destination"] == "https://example.com/watch/demo"
    assert not any(capabilities("official_link").values())
    for reference in (
        "https://example.invalid/file.mp4",
        "http://127.0.0.1:8175/other.mp4",
        DEMO_REF + "?token=irrelevant",
    ):
        with pytest.raises(ValueError):
            checked_remote("synthetic-loopback", reference)


def test_episode_and_source_priority(
    seeded: Engine, files: Path, setup: tuple[UUID, UUID, Path]
) -> None:
    rights = provenance("StreamX", "Synthetic", "", "Generator")
    with Session(seeded) as db:
        episode = playable_for(db, "the-ledger-room", 1, 1)
        register_source(db, episode, "local_mp4", files / "ledger-demo.mp4", rights)
        better = register_source(
            db, setup[0], "local_mp4", files / "sunday-demo.mp4", rights, priority=1
        )
        db.commit()
    with client() as c:
        season = c.get("/api/v1/catalogue/titles/the-ledger-room/seasons").json()[0][
            "id"
        ]
        result = c.get(f"/api/v1/catalogue/seasons/{season}/episodes").json()[0]
        assert result["playback_available"] and result["playable_id"] == str(episode)
        playback = authorize(c, setup[0])
    with Session(seeded) as db:
        row = db.get(PlaybackSession, UUID(str(playback["id"])))
        assert row is not None and row.source_id == better


def test_storage_and_range_safety(tmp_path: Path) -> None:
    store = LocalStorage(tmp_path)
    with pytest.raises(ValueError):
        store.path("../outside.mp4")
    key = "a" * 64 + ".mp4"
    external = tmp_path.parent / "outside-probe.txt"
    external.write_text("unrelated")
    (tmp_path / key).symlink_to(external)
    with pytest.raises(ValueError):
        store.open(key)
    assert byte_range("bytes=-100", 10) == (0, 9)
    assert byte_range("bytes=5-99", 10) == (5, 9)
