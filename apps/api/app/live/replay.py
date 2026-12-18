"""Bounded private snapshots of the final authorized DVR window."""

import re
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from ..auth.routes import now
from .models import Broadcast
from .service import artifact, live_root, media_window, playlist

MAX_REPLAY_BYTES = 16 * 1024 * 1024
REPLAY_QUOTA = 8 * MAX_REPLAY_BYTES
REPLAY_AGE = timedelta(hours=24)
ARCHIVE = re.compile(r"archive-([a-f0-9]{32})\.mp4")


def archive_path(identifier: UUID) -> Path:
    return live_root() / f"archive-{identifier.hex}.mp4"


def capture(identifier: UUID, adaptive: bool) -> bool:
    name = "v1.m3u8" if adaptive else "live.m3u8"
    prefix = "v1-" if adaptive else ""
    try:
        window = media_window(identifier, name, playlist(identifier, name))
        root = live_root()
        used = sum(path.stat().st_size for path in root.glob("archive-*.mp4"))
        if used >= REPLAY_QUOTA:
            return False
        with TemporaryDirectory(prefix=".replay-", dir=root) as folder:
            transport = Path(folder) / "input.ts"
            target = Path(folder) / "output.mp4"
            total = 0
            with transport.open("wb") as destination:
                for sequence in list(window)[-15:]:
                    stream, size = artifact(identifier, f"{prefix}part{sequence}.ts")
                    with stream:
                        total += size
                        if total > MAX_REPLAY_BYTES:
                            return False
                        shutil.copyfileobj(stream, destination, length=64 * 1024)
            result = subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file",
                    "-f",
                    "mpegts",
                    "-i",
                    str(transport),
                    "-map",
                    "0:v:0",
                    "-map",
                    "0:a:0",
                    "-c",
                    "copy",
                    "-movflags",
                    "+faststart",
                    "-fs",
                    str(MAX_REPLAY_BYTES),
                    str(target),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
                check=False,
            )
            if (
                result.returncode
                or not target.is_file()
                or not 0
                < target.stat().st_size
                <= min(MAX_REPLAY_BYTES, REPLAY_QUOTA - used)
            ):
                return False
            target.replace(archive_path(identifier))
            return True
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False


def reconcile(factory: sessionmaker[Session], root: Path) -> None:
    stamp = now()
    with factory.begin() as db:
        for path in root.iterdir():
            match = ARCHIVE.fullmatch(path.name)
            if match:
                identifier = UUID(hex=match[1])
                row = db.get(Broadcast, identifier, with_for_update=True)
                if (
                    row is None
                    or not row.archive_until
                    or row.archive_until <= stamp
                    or row.replay_job_id
                ):
                    path.unlink(missing_ok=True)
                    if row is not None:
                        row.archive_until = None
            elif (
                path.name.startswith(".replay-")
                and path.is_dir()
                and not path.is_symlink()
            ):
                shutil.rmtree(path)
