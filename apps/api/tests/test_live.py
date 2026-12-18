"""PostgreSQL live channel lifecycle and protected delivery."""

# ruff: noqa: F811
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from test_database import engine, seeded  # noqa: F401
from test_identity import address, client, connect, headers, login, register  # noqa: F401
from test_ingest import admin_login

from app.auth.routes import now
from app.live.models import Broadcast
from app.live.service import claim, digest

ADMIN = "/api/v1/admin/live"
PUBLIC = "/api/v1/live"


def test_live_authorization_and_states(
    seeded: Engine, connect: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STREAMX_LIVE_ROOT", str(tmp_path))
    with client() as admin, client() as viewer, client() as guest:
        admin_login(admin, seeded)
        email = address()
        assert register(viewer, email) == 202
        assert login(viewer, email) == 200
        channel = {
            "slug": "test-live",
            "name": "Synthetic Test Channel",
            "published": True,
        }
        assert (
            viewer.post(
                ADMIN + "/channels", json=channel, headers=headers(viewer)
            ).status_code
            == 403
        )
        assert admin.post(ADMIN + "/channels", json=channel).status_code == 403
        created = admin.post(ADMIN + "/channels", json=channel, headers=headers(admin))
        assert created.status_code == 201, created.text
        endpoint = ADMIN + "/channels/" + created.json()["id"] + "/broadcast"
        publish = {"authorized": True, "rights_note": "Synthetic FFmpeg video"}
        assert (
            admin.post(
                endpoint, json={**publish, "authorized": False}, headers=headers(admin)
            ).status_code
            == 422
        )
        scheduled = admin.post(endpoint, json=publish, headers=headers(admin))
        assert scheduled.status_code == 201, scheduled.text
        assert guest.get(PUBLIC + "/channels").json()[0]["status"] == "scheduled"
        assert (
            admin.post(endpoint, json=publish, headers=headers(admin)).status_code
            == 409
        )
        identifier = UUID(scheduled.json()["broadcast_id"])
        secret = scheduled.json()["stream_key"]
        url = PUBLIC + f"/broadcasts/{identifier}/live.m3u8"
        assert guest.get(url).status_code == 401
        assert viewer.get(url).status_code == 404
        with Session(seeded) as db, db.begin():
            row = db.get(Broadcast, identifier)
            assert row is not None and row.credential_digest == digest(secret)
            assert not claim(db, identifier, "x" * 43)
            assert claim(db, identifier, secret)
            assert not claim(db, identifier, secret)
            row.status = "live"
            row.heartbeat_at = now()
        folder = tmp_path / identifier.hex
        folder.mkdir()
        (folder / "live.m3u8").write_text("#EXTM3U\n", encoding="ascii")
        assert viewer.get(url).status_code == 200
        assert (
            viewer.get(PUBLIC + f"/broadcasts/{identifier}/source.mp4").status_code
            == 404
        )
        stopped = admin.delete(
            ADMIN + f"/broadcasts/{identifier}", headers=headers(admin)
        )
        assert stopped.status_code == 204
        assert viewer.get(url).status_code == 404
        assert guest.get(PUBLIC + "/channels").json()[0]["status"] == "offline"
        with Session(seeded) as db, db.begin():
            assert not claim(db, identifier, secret)

        second = admin.post(endpoint, json=publish, headers=headers(admin)).json()
        with Session(seeded) as db, db.begin():
            identifier = UUID(second["broadcast_id"])
            row = db.get(Broadcast, identifier)
            assert row is not None
            row.publish_before = now() - timedelta(seconds=1)
            assert not claim(db, identifier, second["stream_key"])
            row.status = "failed"
        assert guest.get(PUBLIC + "/channels").json()[0]["status"] == "failed"


def test_live_playlist_rejects_sequence_gaps_and_foreign_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from uuid import uuid4

    from app.live.service import ready

    identifier = uuid4()
    monkeypatch.setenv("STREAMX_LIVE_ROOT", str(tmp_path))
    folder = tmp_path / identifier.hex
    folder.mkdir()
    for i in (40, 41):
        (folder / f"part{i}.ts").write_bytes(b"synthetic")
    manifest = folder / "live.m3u8"
    lines = (
        "#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXT-X-INDEPENDENT-SEGMENTS\n"
        "#EXT-X-MEDIA-SEQUENCE:40\n#EXTINF:2.000000,\n"
        "#EXT-X-PROGRAM-DATE-TIME:2026-01-01T00:00:00.000+00:00\npart40.ts\n"
        "#EXTINF:2.000000,\n#EXT-X-PROGRAM-DATE-TIME:2026-01-01T00:00:02.000+00:00\npart41.ts\n"
    )
    manifest.write_text(lines, encoding="ascii")
    assert ready(identifier)
    manifest.write_text(lines.replace("part41.ts", "part42.ts"), encoding="ascii")
    assert not ready(identifier)
    manifest.write_text(lines.replace("part41.ts", "../part41.ts"), encoding="ascii")
    assert not ready(identifier)
