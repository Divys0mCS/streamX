"""PostgreSQL live channel lifecycle and protected delivery."""

# ruff: noqa: F811
from datetime import timedelta
import subprocess
from http.server import HTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Engine, event
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from test_database import engine, seeded  # noqa: F401
from test_identity import address, client, connect, headers, login, register  # noqa: F401
from test_ingest import admin_login
from test_media_jobs import transport  # noqa: F401

from app.jobs import worker
from app.jobs.models import MediaJob
from app.live.replay import archive_path, capture, reconcile
from app.live import worker as live_worker
from app.live.worker import encoder
from app.media.models import MediaSource
from app.media.register import playable_for

from app.auth.routes import now
from app.live.models import Broadcast
from app.live.service import claim, digest, dvr_limits

ADMIN = "/api/v1/admin/live"
PUBLIC = "/api/v1/live"


def test_publish_callback_denies_failed_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = sessionmaker()

    def fail_commit(_session: Session) -> None:
        raise SQLAlchemyError("simulated commit failure")

    event.listen(factory, "before_commit", fail_commit)
    monkeypatch.setattr(live_worker, "claim", lambda *_: True)
    with HTTPServer(
        ("127.0.0.1", 0), live_worker.notifier(factory, "fixture")
    ) as server:
        server.timeout = 3
        listener = Thread(target=server.handle_request)
        listener.start()
        data = urlencode(
            {
                "app": "live",
                "name": "12345678-1234-1234-1234-123456789abc",
                "key": "fixture",
            }
        ).encode()
        request = Request(f"http://127.0.0.1:{server.server_port}/publish", data=data)
        try:
            with pytest.raises(HTTPError) as rejected:
                urlopen(request, timeout=3).close()
            assert rejected.value.code == 403
            rejected.value.close()
        finally:
            listener.join(timeout=4)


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


def test_program_guide_timezones_overlap_and_visibility(
    seeded: Engine,
    connect: None,
) -> None:
    from datetime import timezone

    with client() as admin, client() as guest:
        admin_login(admin, seeded)
        payload = {"slug": "guide-test", "name": "Guide Test", "published": True}
        created = admin.post(ADMIN + "/channels", json=payload, headers=headers(admin))
        assert created.status_code == 201
        channel = created.json()["id"]
        editor = ADMIN + f"/channels/{channel}/programs"
        guide = PUBLIC + f"/channels/{channel}/guide"
        start = (now() - timedelta(minutes=5)).astimezone(
            timezone(timedelta(hours=5, minutes=30))
        )
        end = start + timedelta(minutes=15)
        program = {
            "name": "Now",
            "starts_at": start.isoformat(),
            "ends_at": end.isoformat(),
        }
        assert (
            admin.post(
                editor,
                json={**program, "starts_at": start.replace(tzinfo=None).isoformat()},
                headers=headers(admin),
            ).status_code
            == 422
        )
        first = admin.post(editor, json=program, headers=headers(admin))
        assert first.status_code == 201
        assert (
            admin.post(
                editor, json={**program, "name": "Overlapping"}, headers=headers(admin)
            ).status_code
            == 409
        )
        second = admin.post(
            editor,
            json={
                "name": "Next",
                "starts_at": end.isoformat(),
                "ends_at": (end + timedelta(minutes=10)).isoformat(),
            },
            headers=headers(admin),
        )
        assert second.status_code == 201
        assert [item["name"] for item in guest.get(guide).json()] == ["Now", "Next"]
        assert (
            admin.delete(
                editor + "/" + first.json()["id"], headers=headers(admin)
            ).status_code
            == 204
        )
        assert guest.get(guide).json()[0]["name"] == "Next"
        assert (
            admin.post(
                ADMIN + f"/channels/{channel}",
                json={**payload, "published": False},
                headers=headers(admin),
            ).status_code
            == 200
        )
        assert guest.get(guide).status_code == 404


def test_replay_archive_approval_worker_and_expiry(
    seeded: Engine,
    connect: None,
    transport: worker.Worker,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from urllib.parse import urlsplit

    live = tmp_path / "live"
    live.mkdir()
    monkeypatch.setenv("STREAMX_LIVE_ROOT", str(live))
    monkeypatch.setenv("STREAMX_LIVE_DVR_SECONDS", "24")
    assert dvr_limits(True)[0] == 12
    with client() as admin, client() as guest:
        admin_login(admin, seeded)
        channel = admin.post(
            ADMIN + "/channels",
            headers=headers(admin),
            json={"name": "Replay Test", "slug": "replay-test"},
        ).json()["id"]
        scheduled = admin.post(
            ADMIN + f"/channels/{channel}/broadcast",
            headers=headers(admin),
            json={
                "authorized": True,
                "rights_note": "Synthetic replay",
                "archive_replay": True,
            },
        )
        assert scheduled.status_code == 201
        identifier = UUID(scheduled.json()["broadcast_id"])
        folder = live / identifier.hex
        folder.mkdir()
        cmd = encoder(1935, identifier, "fixture", False)
        cmd[cmd.index("-protocol_whitelist") : cmd.index("-map")] = [
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=640x360:r=24[out0];sine=sample_rate=48000[out1]",
        ]
        cmd[cmd.index("-t") + 1] = "8"
        subprocess.run(cmd, cwd=folder, timeout=15, check=True)
        assert capture(identifier, False)
        with transport.factory.begin() as db:
            broadcast = db.get(Broadcast, identifier)
            assert broadcast is not None
            broadcast.status = "offline"
            broadcast.archive_until = now() + timedelta(hours=1)
            playable = playable_for(db, "the-last-monsoon")
        endpoint = ADMIN + f"/broadcasts/{identifier}/replay"
        payload = {
            "playable_id": str(playable),
            "confirmed": True,
            "rights_holder": "Synthetic owner",
            "license": "Test fixture",
            "origin": "FFmpeg",
        }
        assert (
            guest.post(endpoint, json=payload, headers=headers(guest)).status_code
            == 401
        )
        response = admin.post(endpoint, json=payload, headers=headers(admin))
        assert response.status_code == 202, response.text
        job_id = UUID(response.json()["job_id"])
        assert (
            admin.post(endpoint, json=payload, headers=headers(admin)).json()
            == response.json()
        )
        transport.once()
        with transport.factory() as db:
            job = db.get(MediaJob, job_id)
            assert job is not None and job.status == "succeeded", (
                job.error if job else None
            )
            source = db.get(MediaSource, job.source_id)
            assert source is not None and source.rights_expires_at is not None
        reconcile(transport.factory, live)
        assert not archive_path(identifier).exists()
        playback = admin.post(
            "/api/v1/playback/sessions",
            headers=headers(admin),
            json={"playable_id": str(playable)},
        )
        assert playback.status_code == 201
        reference = urlsplit(playback.json()["reference"]).path.replace(
            "/playback-api", "/api/v1/playback/sessions"
        )
        media = admin.get(reference, headers={"Range": "bytes=0-31"})
        assert media.status_code == 206 and b"ftyp" in media.content
        with transport.factory.begin() as db:
            source = db.get(MediaSource, source.id)
            assert source is not None
            source.rights_expires_at = now() - timedelta(seconds=1)
        assert admin.get(reference).status_code == 404
