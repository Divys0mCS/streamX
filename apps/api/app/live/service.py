"""Basic live authorization, state transitions and private HLS storage."""

import hashlib
import os
import re
import secrets
import stat
from datetime import datetime, timedelta
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth.routes import now
from ..media.storage import LocalStorage
from .models import Broadcast, Channel

NAME = re.compile(r"(?:live\.m3u8|v[01]\.m3u8|(?:v[01]-)?part[0-9]{1,9}\.ts)")
KEY = re.compile(r"[A-Za-z0-9_-]{43}")
FRESHNESS = timedelta(seconds=10)
MAX_OUTPUT = 48 * 1024 * 1024
MAX_WINDOW = 60
MAX_SEGMENT = 4 * 1024 * 1024


def dvr_limits(adaptive: bool) -> tuple[int, int]:
    seconds = int(os.getenv("STREAMX_LIVE_DVR_SECONDS", "12"))
    mib = int(os.getenv("STREAMX_LIVE_DVR_MIB", "48"))
    if not 12 <= seconds <= 120 or not 8 <= mib <= 48:
        raise ValueError("DVR limits must be 12–120 seconds and 8–48 MiB")
    size = mib * 1024 * 1024
    # Allow the muxer headroom for peak bitrates and the older-segment grace.
    peak_bytes = 512 * 1024 if adaptive else 320 * 1024
    return min(seconds // 2, size // peak_bytes - 3), size


def digest(secret: str) -> str:
    return hashlib.sha256(secret.encode("ascii")).hexdigest()


def claim(db: Session, identifier: UUID, secret: str) -> bool:
    if not KEY.fullmatch(secret):
        return False
    row = db.get(Broadcast, identifier, with_for_update=True)
    stamp = now()
    if (
        row is None
        or row.status != "scheduled"
        or row.claimed_at is not None
        or row.publish_before <= stamp
        or row.credential_digest is None
        or not secrets.compare_digest(row.credential_digest, digest(secret))
    ):
        return False
    row.claimed_at = stamp
    row.credential_digest = None
    return True


def finish(row: Broadcast, status: str) -> None:
    row.status = status
    row.credential_digest = None
    row.ended_at = now()


def is_live(row: Broadcast | None) -> bool:
    return bool(
        row
        and row.status == "live"
        and row.heartbeat_at
        and now() - row.heartbeat_at < FRESHNESS
    )


def channels(db: Session, public: bool) -> list[tuple[Channel, Broadcast | None]]:
    latest = (
        select(Broadcast.id)
        .where(Broadcast.channel_id == Channel.id)
        .order_by(Broadcast.created_at.desc(), Broadcast.id.desc())
        .limit(1)
        .correlate(Channel)
        .scalar_subquery()
    )
    statement = select(Channel, Broadcast).outerjoin(Broadcast, Broadcast.id == latest)
    if public:
        statement = statement.where(Channel.published.is_(True))
    return [
        (row[0], row[1])
        for row in db.execute(statement.order_by(Channel.slug).limit(50))
    ]


def live_root() -> Path:
    raw = os.getenv("STREAMX_LIVE_ROOT")
    if not raw:
        raise FileNotFoundError("Live output root is not configured")
    return LocalStorage(Path(raw)).root


def artifact(identifier: UUID, name: str) -> tuple[BinaryIO, int]:
    if not NAME.fullmatch(name):
        raise ValueError("Invalid live file")
    folder = live_root() / identifier.hex
    path = folder / name
    if folder.is_symlink() or path.is_symlink():
        raise ValueError("Invalid live file")
    file = os.fdopen(
        os.open(
            path,
            os.O_RDONLY
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0)
            | getattr(os, "O_BINARY", 0),
        ),
        "rb",
    )
    info = os.fstat(file.fileno())
    limit = 8192 if name.endswith(".m3u8") else MAX_SEGMENT
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
        file.close()
        raise ValueError("Invalid live file")
    return file, info.st_size


def playlist(identifier: UUID, name: str) -> list[str]:
    file, _ = artifact(identifier, name)
    with file:
        return file.read(8192).decode("ascii").splitlines()


def media_window(identifier: UUID, name: str, lines: list[str]) -> dict[int, datetime]:
    prefix = "" if name == "live.m3u8" else name.removesuffix(".m3u8") + "-"
    if (
        lines[:1] != ["#EXTM3U"]
        or "#EXT-X-TARGETDURATION:2" not in lines
        or "#EXT-X-INDEPENDENT-SEGMENTS" not in lines
    ):
        raise ValueError("Invalid live header")
    sequence = next(
        (line[22:] for line in lines if line.startswith("#EXT-X-MEDIA-SEQUENCE:")), ""
    )
    if not re.fullmatch(r"[0-9]{1,9}", sequence):
        raise ValueError("Invalid live sequence")
    window: dict[int, datetime] = {}
    duration = None
    timestamp = None
    for line in lines:
        if line.startswith("#EXTINF:"):
            duration = float(line[8:].split(",", 1)[0])
        elif line.startswith("#EXT-X-PROGRAM-DATE-TIME:"):
            timestamp = datetime.fromisoformat(line.split(":", 1)[1])
        elif line and not line.startswith("#"):
            seq = int(sequence) + len(window)
            if (
                line != f"{prefix}part{seq}.ts"
                or duration is None
                or not 0 < duration <= 2.1
                or timestamp is None
                or timestamp.tzinfo is None
                or (window and timestamp <= window[seq - 1])
            ):
                raise ValueError("Invalid live segment")
            stream, _ = artifact(identifier, line)
            stream.close()
            window[seq] = timestamp
            timestamp = duration = None
    if not 2 <= len(window) <= MAX_WINDOW:
        raise ValueError("Invalid live window")
    return window


def ready(identifier: UUID) -> bool:
    try:
        lines = playlist(identifier, "live.m3u8")
        if lines[:1] != ["#EXTM3U"]:
            return False
        if any(line.startswith("#EXT-X-STREAM-INF:") for line in lines):
            if [line for line in lines if line and not line.startswith("#")] != [
                "v0.m3u8",
                "v1.m3u8",
            ]:
                return False
            low = media_window(identifier, "v0.m3u8", playlist(identifier, "v0.m3u8"))
            high = media_window(identifier, "v1.m3u8", playlist(identifier, "v1.m3u8"))
            overlap = low.keys() & high.keys()
            return bool(overlap) and all(
                abs((low[seq] - high[seq]).total_seconds()) <= 0.05 for seq in overlap
            )
        return bool(media_window(identifier, "live.m3u8", lines))
    except (OSError, ValueError):
        return False
