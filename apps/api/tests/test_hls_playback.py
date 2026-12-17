"""Integrated HLS exercised against PostgreSQL, FFmpeg and the demo origin."""
# ruff: noqa: F401, F811

from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session

from app.auth.models import LoginSession
from app.auth.routes import now
from app.db.models import Title
from app.media import routes
from app.media.hls import playlist
from app.media.hls_register import register_hls
from app.media.models import MediaSource, PlaybackSession
from app.media.providers import DEMO_HLS_REF, DEMO_REF
from app.media.register import playable_for, provenance, register_source
from test_database import engine, seeded
from test_identity import address, client, headers, login, register
from test_playback import (
    BASE,
    authorize,
    files,
    independent_origin,
    setup,
)  # noqa: F401


def test_hls_delivery_and_renewal(
    setup: tuple[UUID, UUID, Path], seeded: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, parent, mp4 = setup
    folder = mp4.with_suffix(".hls")
    started = now()
    with Session(seeded) as db:
        source_id = register_hls(db, parent)
        assert register_hls(db, parent) == source_id
        source = db.get(MediaSource, source_id)
        assert source and source.asset_id
        source.rights_expires_at = started + timedelta(minutes=22)
        db.commit()
    parts = playlist(folder)
    assert len(parts) == 10 and sum(duration for _, duration in parts) == 20
    with client() as viewer, client() as other:
        playback = authorize(viewer, owner)
        assert playback["source_type"] == "local_hls"
        assert playback["player"] == "hls"
        capability = playback["capabilities"]
        assert isinstance(capability, dict)
        assert (
            capability["speed"]
            and not capability["quality"]
            and not capability["subtitles"]
        )
        session_id = UUID(str(playback["id"]))
        session = f"{BASE}/{session_id}"
        manifest = session + "/hls/index.m3u8"
        segment = session + "/hls/part0000.ts"
        assert other.get(manifest).status_code == 401
        email = address()
        assert register(other, email) == 202 and login(other, email) == 200
        assert other.get(segment).status_code == 404
        assert other.post(session + "/renew", headers=headers(other)).status_code == 404
        response = viewer.get(manifest)
        assert response.content == (folder / "index.m3u8").read_bytes()
        assert response.headers["content-type"] == "application/vnd.apple.mpegurl"
        assert response.headers["cache-control"] == "no-store"
        assert viewer.head(segment).headers["content-type"] == "video/mp2t"
        assert viewer.get(segment).content == (folder / "part0000.ts").read_bytes()
        assert viewer.get(session + "/media").status_code == 404
        assert viewer.get(session + "/hls/part9999.ts").status_code == 404
        assert viewer.post(session + "/renew").status_code == 403

        monkeypatch.setattr(routes, "now", lambda: started + timedelta(minutes=19))
        with Session(seeded) as db:
            row = db.get(PlaybackSession, session_id)
            assert row
            auth = db.get(LoginSession, row.login_id)
            assert auth
            auth.expires_at = started + timedelta(minutes=21)
            db.commit()
        renewed = viewer.post(session + "/renew", headers=headers(viewer))
        assert renewed.status_code == 200
        assert renewed.json()["id"] == playback["id"]
        assert renewed.json()["reference"] == playback["reference"]
        assert datetime.fromisoformat(
            renewed.json()["expires_at"]
        ) == started + timedelta(minutes=21)
        monkeypatch.setattr(
            routes, "now", lambda: started + timedelta(minutes=20, seconds=30)
        )
        assert viewer.get(segment).status_code == 200
        assert viewer.delete(session, headers=headers(viewer)).status_code == 204
        assert viewer.get(segment).status_code == 404
        assert (
            viewer.post(session + "/renew", headers=headers(viewer)).status_code == 404
        )
    with Session(seeded) as db:
        source = db.get(MediaSource, source_id)
        assert source
        source.enabled = False
        db.commit()


def test_hls_episode_visibility_and_package_integrity(
    setup: tuple[UUID, UUID, Path],
    files: Path,
    seeded: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with Session(seeded) as db:
        episode = playable_for(db, "the-ledger-room", 1, 1)
        source = register_source(
            db,
            episode,
            "local_mp4",
            files / "ledger-demo.mp4",
            provenance("streamX", "Synthetic", "", "FFmpeg test pattern"),
        )
        hls = register_hls(db, source)
        db.commit()
    with client() as viewer:
        playback = authorize(viewer, episode)
        assert playback["source_type"] == "local_hls"
        url = f"{BASE}/{playback['id']}"
        with Session(seeded) as db:
            db.execute(
                update(Title)
                .where(Title.slug == "the-ledger-room")
                .values(published=False)
            )
            db.commit()
        assert viewer.get(url + "/hls/index.m3u8").status_code == 404
        assert viewer.post(url + "/renew", headers=headers(viewer)).status_code == 404
        with Session(seeded) as db:
            db.execute(
                update(Title)
                .where(Title.slug == "the-ledger-room")
                .values(published=True)
            )
            db.commit()
        folder = next(setup[2].parent.glob("*.hls"))
        manifest = folder / "index.m3u8"
        valid = manifest.read_text()
        manifest.write_text(valid.replace("part0000.ts", "../part0000.ts"))
        with pytest.raises(ValueError, match="reference"):
            playlist(folder)
        assert viewer.get(url + "/hls/index.m3u8").status_code == 404
        assert viewer.get(url + "/hls/part0000.ts").status_code == 404
        manifest.write_text(valid)
        stamp = now()
        monkeypatch.setattr(routes, "now", lambda: stamp + timedelta(minutes=21))
        assert viewer.get(url + "/hls/part0000.ts").status_code == 404
        assert viewer.post(url + "/renew", headers=headers(viewer)).status_code == 404
    with Session(seeded) as db:
        assert (
            db.scalar(select(MediaSource.kind).where(MediaSource.id == hls))
            == "local_hls"
        )


def test_remote_hls_stays_at_the_synthetic_origin(
    setup: tuple[UUID, UUID, Path],
    files: Path,
    independent_origin: None,
    seeded: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STREAMX_DEMO_REMOTE", "1")
    with Session(seeded) as db:
        owner = playable_for(db, "signal-beyond")
        parent = register_source(
            db,
            owner,
            "remote_mp4",
            files / "signal-demo.mp4",
            provenance("streamX", "Synthetic", "", "FFmpeg test pattern"),
            reference=DEMO_REF,
        )
        register_hls(db, parent, files)
        db.commit()
    assert not list(setup[2].parent.glob("*.hls"))
    assert len(playlist(files / "signal-hls")) == 10
    with client() as viewer:
        playback = authorize(viewer, owner)
        assert playback["source_type"] == "remote_hls"
        assert playback["reference"] == DEMO_HLS_REF
        url = f"{BASE}/{playback['id']}"
        assert viewer.get(url + "/hls/index.m3u8").status_code == 404
        with Session(seeded) as db:
            db.execute(
                update(MediaSource)
                .where(MediaSource.id == parent)
                .values(enabled=False)
            )
            db.commit()
        assert viewer.get(url).status_code == 404
