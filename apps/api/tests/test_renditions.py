"""Real PostgreSQL, Redis and FFmpeg rendition workflows."""

# ruff: noqa: F401, F811
import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, select, update

from app.auth.routes import now
from app.db.models import Title
from app.jobs import hls_package, renditions, transcode, worker
from app.jobs.models import MediaJob, RenditionSet
from app.jobs.staging import path_for
from app.media.register import playable_for
from app.media.s3 import S3Storage
from test_database import engine, seeded
from test_identity import client, connect, headers, login, register
from test_ingest import ADMIN, admin_login
from test_media_jobs import staged, state, transport


@pytest.fixture(scope="module")
def specimens(tmp_path_factory: pytest.TempPathFactory) -> dict[int, Path]:
    root = tmp_path_factory.mktemp("rendition-inputs")
    subtitle = root / "demo.srt"
    subtitle.write_text("1\n00:00:00,100 --> 00:00:02,000\nSynthetic caption\n")
    result = {}
    for width, height in [(640, 360), (1280, 720), (1920, 1080)]:
        folder = root / str(height)
        folder.mkdir()
        path = folder / "monsoon-demo.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-f",
                "lavfi",
                "-i",
                f"testsrc2=size={width}x{height}:rate=24:duration=4.25",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:sample_rate=48000:duration=4.25",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=880:sample_rate=48000:duration=4.25",
                "-i",
                str(subtitle),
                "-map",
                "0:v",
                "-map",
                "1:a",
                "-map",
                "2:a",
                "-map",
                "3:s",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-crf",
                "29",
                "-threads:v",
                "2",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-c:s",
                "mov_text",
                "-metadata:s:a:0",
                "language=eng",
                "-metadata:s:a:1",
                "language=spa",
                str(path),
            ],
            check=True,
            timeout=30,
        )
        result[height] = path
    return result


def queue(
    transport: worker.Worker,
    sample: Path,
    title: str,
    heights: list[int],
    backend: str = "local",
) -> UUID:
    identifier = staged(transport, sample.parent, title)
    with transport.factory.begin() as db:
        job = db.get(MediaJob, identifier)
        assert job
        job.rendition_heights = heights
        job.backend = backend
    return identifier


def batch_for(transport: worker.Worker, job_id: UUID) -> RenditionSet:
    with transport.factory() as db:
        batch = db.scalar(select(RenditionSet).where(RenditionSet.job_id == job_id))
        assert batch is not None
        db.expunge(batch)
        return batch


def test_private_aligned_ladder(
    transport: worker.Worker,
    specimens: dict[int, Path],
    seeded: Engine,
    connect: None,
) -> None:
    with transport.factory() as db:
        playable = playable_for(db, "the-last-monsoon")
    with client() as operator, client() as guest:
        admin_login(operator, seeded)
        response = operator.put(
            f"{ADMIN}/uploads/{playable}?transcode=true",
            content=specimens[720].read_bytes(),
            headers={
                **headers(operator),
                "Content-Type": "video/mp4",
                "X-StreamX-Provenance": '{"rights_holder":"Synthetic owner","license":"Test fixture",'
                '"origin":"FFmpeg","confirmed":true}',
            },
        )
        assert response.status_code == 202, response.text
        job_id = UUID(response.json()["id"])
        assert response.json()["rendition_heights"] == [360, 480, 720, 1080]
        assert guest.get(f"{ADMIN}/jobs/{job_id}").status_code == 401
        assert operator.get(f"{ADMIN}/jobs/{job_id}").json()["renditions"] is None
        start = monotonic()
        transport.once()
        elapsed = monotonic() - start
        done = operator.get(f"{ADMIN}/jobs/{job_id}").json()
        assert done["status"] == "succeeded", done
        assert done["progress"] == 100
        manifest = done["renditions"]
        rows = manifest["renditions"]
        assert [row["height"] for row in rows] == [360, 480, 720]
        assert all(row["validated"] and row["duration_ms"] == 4250 for row in rows)
        assert all(row["keyframes_ms"] == [0, 2000, 4000] for row in rows)
        assert all(
            row["audio_tracks"] == 2 and row["subtitle_tracks"] == 1 for row in rows
        )
        batch = batch_for(transport, job_id)
        folder = renditions.output_path(batch.id)
        assert batch.status == "ready" and not path_for(job_id).exists()
        for row in rows:
            assert transcode.fingerprint(folder / row["name"]) == row["sha256"]
        assert len(list(folder.iterdir())) == 5
        assert (folder / "thumbnail.jpg").read_bytes().startswith(b"\xff\xd8")
        playback = operator.post(
            "/api/v1/playback/sessions",
            headers=headers(operator),
            json={"playable_id": str(playable)},
        )
        assert (
            playback.status_code == 201
            and playback.json()["source_type"] == "local_mp4"
        )
        assert playback.json()["player"] == "adaptive_hls"
        base = f"/api/v1/playback/sessions/{playback.json()['id']}"
        master_url = base + "/abr/master.m3u8"
        master = operator.get(master_url)
        assert master.status_code == 200
        assert master.headers["content-type"] == "application/vnd.apple.mpegurl"
        assert "no-store" in master.headers["cache-control"]
        assert 'LANGUAGE="es"' in master.text and "TYPE=SUBTITLES" in master.text
        assert manifest["hls"]["segments"] == 3
        assert guest.get(master_url).status_code == 401
        assert register(guest, "abr-viewer@example.com") == 202
        assert login(guest, "abr-viewer@example.com") == 200
        assert guest.get(master_url).status_code == 404
        for name in manifest["hls"]["objects"]:
            response = operator.get(base + "/abr/" + name)
            assert response.status_code == 200
            assert response.content == (folder / "hls" / name).read_bytes()
        fragment = base + "/abr/v720-0001.m4s"
        response = operator.get(fragment, headers={"Range": "bytes=0-15"})
        assert response.status_code == 206
        assert response.content == (folder / "hls" / "v720-0001.m4s").read_bytes()[:16]
        assert operator.head(fragment).status_code == 200
        assert operator.get(base + "/abr/v1080-0000.m4s").status_code == 404
        assert (
            operator.get(base + "/media", headers={"Range": "bytes=0-15"}).status_code
            == 206
        )
        renewal = operator.post(base + "/renew", headers=headers(operator))
        assert renewal.status_code == 200
        assert renewal.json()["reference"] == playback.json()["reference"]
        with transport.factory.begin() as db:
            db.execute(
                update(Title)
                .where(Title.slug == "the-last-monsoon")
                .values(published=False)
            )
        assert operator.get(fragment).status_code == 404
        with transport.factory.begin() as db:
            db.execute(
                update(Title)
                .where(Title.slug == "the-last-monsoon")
                .values(published=True)
            )
        assert operator.delete(base, headers=headers(operator)).status_code == 204
        assert operator.get(master_url).status_code == 404
        print(
            "720p synthetic ladder: output bytes",
            sum(row["size"] for row in rows),
            "HLS bytes",
            sum(manifest["hls"]["objects"].values()),
            "elapsed seconds",
            round(elapsed, 2),
        )

    orphan = uuid4()
    output = renditions.output_path(orphan)
    output.mkdir()
    (output / "360p.mp4").write_bytes(b"partial")
    work = renditions.work_path(orphan)
    work.mkdir()
    (work / "thumbnail.jpg").write_bytes(b"partial")
    with transport.factory.begin() as db:
        db.add(
            RenditionSet(
                id=orphan,
                job_id=job_id,
                backend="local",
                status="pending",
                cleanup_at=now(),
            )
        )
    renditions.reconcile(transport.factory)
    assert not output.exists() and not work.exists() and folder.is_dir()


def test_s3_1080p_rendition(
    transport: worker.Worker,
    specimens: dict[int, Path],
    monkeypatch: pytest.MonkeyPatch,
    seeded: Engine,
    connect: None,
) -> None:
    endpoint = os.getenv("STREAMX_TEST_S3_ENDPOINT")
    if not endpoint:
        pytest.skip("Set STREAMX_TEST_S3_ENDPOINT to an isolated local S3 emulator")
    assert urlsplit(endpoint).hostname in {"localhost", "127.0.0.1", "::1"}
    monkeypatch.setenv("STREAMX_S3_ENDPOINT", endpoint)
    monkeypatch.setenv("STREAMX_S3_BUCKET", "streamx-test-" + uuid4().hex)
    monkeypatch.setenv("STREAMX_S3_ACCESS_KEY", "test")
    monkeypatch.setenv("STREAMX_S3_SECRET_KEY", "test")
    store = S3Storage()
    store.call("create_bucket", Bucket=store.bucket)
    try:
        job_id = queue(transport, specimens[1080], "ember-line", [1080], "s3")
        transport.once()
        assert state(transport, job_id)[:2] == ("succeeded", 1)
        batch = batch_for(transport, job_id)
        assert batch.manifest is not None
        output = batch.manifest["renditions"][0]
        assert (output["width"], output["height"]) == (1920, 1080)
        assert output["keyframes_ms"] == [0, 2000, 4000]
        objects = store.call("list_objects_v2", Bucket=store.bucket)["Contents"]
        key = store.key(f"{batch.id.hex}/1080p.mp4", "renditions")
        assert any(
            row["Key"] == key and row["Size"] == output["size"] for row in objects
        )
        assert len(objects) == 3 + len(batch.manifest["hls"]["objects"])
        with transport.factory() as db:
            playable = playable_for(db, "ember-line")
        with client() as operator:
            admin_login(operator, seeded)
            playback = operator.post(
                "/api/v1/playback/sessions",
                headers=headers(operator),
                json={"playable_id": str(playable)},
            )
            assert playback.status_code == 201
            base = f"/api/v1/playback/sessions/{playback.json()['id']}/abr/"
            master = operator.get(base + "master.m3u8")
            assert master.status_code == 200 and "RESOLUTION=1920x1080" in master.text
            fragment = operator.get(
                base + "v1080-0000.m4s", headers={"Range": "bytes=0-15"}
            )
            assert fragment.status_code == 206 and len(fragment.content) == 16
        orphan = uuid4()
        name = f"{orphan.hex}/thumbnail.jpg"
        store.put(
            name,
            specimens[360],
            transcode.fingerprint(specimens[360]),
            area="renditions",
        )
        sample = specimens[360]
        store.put(
            f"{orphan.hex}/v360-init.mp4",
            sample,
            transcode.fingerprint(sample),
            area="adaptive",
        )
        master = store.deliver(
            f"{batch.id.hex}/master.m3u8",
            None,
            True,
            area="adaptive",
            expected_size=batch.manifest["hls"]["objects"]["master.m3u8"],
        )
        assert (
            master.status_code == 200
            and master.headers["content-type"] == "application/vnd.apple.mpegurl"
        )
        with transport.factory.begin() as db:
            db.add(
                RenditionSet(
                    id=orphan,
                    job_id=job_id,
                    backend="s3",
                    status="pending",
                    cleanup_at=now(),
                )
            )
        renditions.reconcile(transport.factory)
        remaining = store.call("list_objects_v2", Bucket=store.bucket)["Contents"]
        assert {row["Key"] for row in remaining} == {row["Key"] for row in objects}
        print("1080p synthetic rendition: output bytes", output["size"])
    finally:
        for row in store.call("list_objects_v2", Bucket=store.bucket).get(
            "Contents", []
        ):
            store.call("delete_object", Bucket=store.bucket, Key=row["Key"])
        store.call("delete_bucket", Bucket=store.bucket)


@pytest.mark.parametrize("packaging", [False, True])
def test_cancel_kills_active_encoder(
    transport: worker.Worker,
    specimens: dict[int, Path],
    monkeypatch: pytest.MonkeyPatch,
    seeded: Engine,
    connect: None,
    packaging: bool,
) -> None:
    job_id = queue(transport, specimens[360], "crimson-metro", [360])
    command = hls_package if packaging else transcode
    flag = "-hls_time" if packaging else "libx264"
    original = transcode.run
    with client() as operator:
        admin_login(operator, seeded)
        auth = headers(operator)

        def run(args: list[str], deadline: float, check: Callable[[], None]) -> bytes:
            if args[0] != "ffmpeg" or flag not in args:
                return original(args, deadline, check)
            polls = 0

            def cancel_during_encode() -> None:
                nonlocal polls
                polls += 1
                if polls == 2:
                    result = operator.post(
                        f"{ADMIN}/jobs/{job_id}/cancel", headers=auth, json={}
                    )
                    assert result.status_code == 200
                check()

            index = args.index("-i")
            return original(
                args[:index] + ["-re"] + args[index:], deadline, cancel_during_encode
            )

        monkeypatch.setattr(command, "run", run)
        transport.once()
    assert state(transport, job_id) == ("cancelled", 1, None)
    with transport.factory() as db:
        assert (
            db.scalar(select(RenditionSet).where(RenditionSet.job_id == job_id)) is None
        )
    assert not list(path_for(job_id).parent.glob(".rendition-*"))


def test_failed_output_is_removed_and_retry_succeeds(
    transport: worker.Worker,
    specimens: dict[int, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id = queue(transport, specimens[360], "paper-kingdom", [360])
    fingerprint = transcode.fingerprint

    def fail(path: Path) -> str:
        assert path.exists()
        if path.parent.name != "hls":
            return fingerprint(path)
        raise OSError("simulated storage read failure")

    monkeypatch.setattr(renditions, "fingerprint", fail)
    transport.once()
    assert state(transport, job_id) == ("queued", 1, None)
    with transport.factory.begin() as db:
        assert (
            db.scalar(select(RenditionSet).where(RenditionSet.job_id == job_id)) is None
        )
        job = db.get(MediaJob, job_id)
        assert job and path_for(job_id).is_file()
        job.available_at = now()
    root = renditions.output_path(uuid4()).parent
    assert not list(root.glob("*"))
    monkeypatch.setattr(renditions, "fingerprint", fingerprint)
    transport.once()
    assert state(transport, job_id)[:2] == ("succeeded", 2)
