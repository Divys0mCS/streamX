"""Persisted library and progress over real authenticated PostgreSQL sessions."""

# ruff: noqa: F401, F811
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from app.db.models import Episode, Playable, Title
from app.media.hls_register import register_hls
from app.media.register import playable_for, provenance, register_source
from test_database import engine, seeded
from test_identity import address, client, connect, headers, login, register
from test_playback import BASE, files, setup

LIBRARY = "/api/v1/library"


def authenticate(c: TestClient) -> str:
    email = address()
    assert register(c, email) == 202
    assert login(c, email) == 200
    return email


def playback(c: TestClient, playable: UUID) -> tuple[str, str]:
    response = c.post(BASE, json={"playable_id": str(playable)}, headers=headers(c))
    assert response.status_code == 201
    body = response.json()
    return f"{BASE}/{body['id']}/progress", str(body["source_type"])


def write(
    revision: str | None, position: int, completed: bool = False
) -> dict[str, object]:
    return {
        "revision": revision,
        "write_id": str(uuid4()),
        "position_ms": position,
        "completed": completed,
    }


def test_watchlist_is_private_persistent_and_idempotent(
    seeded: Engine, connect: None
) -> None:
    with Session(seeded) as db:
        title = db.scalar(select(Title.id).where(Title.slug == "the-last-monsoon"))
    assert title is not None
    path = LIBRARY + "/watchlist"
    entry = path + f"/{title}"
    with client() as a, client() as b:
        assert a.get(path).status_code == 401
        email = authenticate(a)
        authenticate(b)
        assert a.put(entry).status_code == 403
        for _ in range(2):
            assert a.put(entry, headers=headers(a)).status_code == 204
        assert a.get(entry).json() == {"saved": True}
        items = a.get(path + "?size=1")
        assert items.headers["Cache-Control"] == "no-store"
        assert len(items.json()["items"]) == 1 and items.json()["has_next"] is False
        assert a.get(path + "?page=101").status_code == 422
        assert b.get(entry).json() == {"saved": False}
        assert b.delete(entry, headers=headers(b)).status_code == 204
    with client() as a:
        assert login(a, email) == 200
        assert a.get(entry).json() == {"saved": True}
        assert a.delete(entry).status_code == 403
        for _ in range(2):
            assert a.delete(entry, headers=headers(a)).status_code == 204
        assert not a.get(path).json()["items"]


def test_movie_progress_serializes_devices_and_deletion(
    setup: tuple[UUID, UUID, Path],
) -> None:
    owner, _, _ = setup
    with client() as a, client() as b, client() as other:
        email = authenticate(a)
        assert login(b, email) == 200
        authenticate(other)
        url_a, source = playback(a, owner)
        url_b, _ = playback(b, owner)
        assert source == "local_mp4"
        assert a.get(url_a).json()["revision"] is None
        assert other.get(url_a).status_code == 404
        assert (
            b.get(url_a).status_code == 404
        )  # A different login cannot reuse the session.
        assert a.put(url_a, json=write(None, 1000)).status_code == 403
        auth_a, auth_b = headers(a), headers(b)
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [
                pool.submit(a.put, url_a, json=write(None, 7000), headers=auth_a),
                pool.submit(b.put, url_b, json=write(None, 9000), headers=auth_b),
            ]
            assert sorted(job.result().status_code for job in jobs) == [200, 409]
        current = b.get(url_b).json()
        assert (
            current["position_ms"] in (7000, 9000) and current["duration_ms"] == 20000
        )
        replay = write(current["revision"], 12000)
        first = b.put(url_b, json=replay, headers=auth_b)
        assert first.status_code == 200
        assert b.put(url_b, json=replay, headers=auth_b).json() == first.json()
        assert a.get(url_a).json()["position_ms"] == 12000
        assert (
            a.get(LIBRARY + "/history?mode=continue").json()["items"][0]["position_ms"]
            == 12000
        )
        assert other.get(LIBRARY + "/history").json()["items"] == []
        revision = first.json()["revision"]
        assert (
            a.put(url_a, json=write(revision, 21000), headers=auth_a).status_code == 422
        )
        assert (
            a.put(url_a, json=write(revision, 1000, True), headers=auth_a).status_code
            == 422
        )
        entry = LIBRARY + f"/history/{owner}"
        assert a.delete(entry).status_code == 403
        assert other.delete(entry, headers=headers(other)).status_code == 204
        assert len(a.get(LIBRARY + "/history").json()["items"]) == 1
        assert a.delete(entry, headers=auth_a).status_code == 204
        assert a.delete(entry, headers=auth_a).status_code == 204
        assert (
            b.put(url_b, json=write(revision, 15000), headers=auth_b).status_code == 409
        )
        assert a.get(LIBRARY + "/history").json()["items"] == []


def test_episode_hls_resume_completion_and_next(
    setup: tuple[UUID, UUID, Path], seeded: Engine, files: Path
) -> None:
    with Session(seeded) as db:
        rights = provenance("streamX", "Synthetic", "", "FFmpeg test pattern")
        episode = playable_for(db, "the-ledger-room", 1, 1)
        current = db.scalar(
            select(Episode)
            .join(Playable, Playable.episode_id == Episode.id)
            .where(Playable.id == episode)
        )
        assert current is not None
        successor = Episode(
            season_id=current.season_id, number=2, name="Next demo episode"
        )
        db.add(successor)
        db.flush()
        next_playable = Playable(episode_id=successor.id)
        db.add(next_playable)
        db.flush()
        following = next_playable.id
        source = register_source(
            db, episode, "local_mp4", files / "ledger-demo.mp4", rights
        )
        register_source(db, following, "local_mp4", files / "sunday-demo.mp4", rights)
        register_hls(db, source)
        db.commit()
    with client() as a:
        authenticate(a)
        path, source_type = playback(a, episode)
        assert source_type == "local_hls"
        assert a.get(path.replace("/progress", "/hls/index.m3u8")).status_code == 200
        assert a.get(path.replace("/progress", "/hls/part0000.ts")).status_code == 200
        assert a.get(path).json()["next_playable_id"] == str(following)
        auth = headers(a)
        saved = a.put(path, json=write(None, 8500), headers=auth)
        assert saved.status_code == 200
        next_session, _ = playback(a, episode)
        assert a.get(next_session).json()["position_ms"] == 8500
        completed = a.put(
            path, json=write(saved.json()["revision"], 19900, True), headers=auth
        )
        assert completed.status_code == 200
        assert completed.json()["completed"] is True
        assert a.get(LIBRARY + "/history?mode=continue").json()["items"] == []
        assert a.get(LIBRARY + "/history").json()["items"][0]["season"] == 1
        restarted = a.put(
            path, json=write(completed.json()["revision"], 0), headers=auth
        )
        assert restarted.status_code == 200 and restarted.json()["completed"] is False
        with Session(seeded) as db:
            db.execute(
                update(Title)
                .where(Title.slug == "the-ledger-room")
                .values(published=False)
            )
            db.commit()
        try:
            assert a.get(path).status_code == 404
            assert a.get(LIBRARY + "/history").json()["items"] == []
        finally:
            with Session(seeded) as db:
                db.execute(
                    update(Title)
                    .where(Title.slug == "the-ledger-room")
                    .values(published=True)
                )
                db.commit()
