"""Basic live authorization, state transitions and private HLS storage."""

import hashlib
import os
import re
import secrets
import stat
from datetime import timedelta
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..auth.routes import now
from ..media.storage import LocalStorage
from .models import Broadcast, Channel

NAME = re.compile(r"(?:live\.m3u8|part[0-9]{1,9}\.ts)")
KEY = re.compile(r"[A-Za-z0-9_-]{43}")
FRESHNESS = timedelta(seconds=10)
MAX_OUTPUT = 48 * 1024 * 1024
MAX_SEGMENT = 4 * 1024 * 1024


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


def ready(identifier: UUID) -> bool:
    try:
        manifest, _ = artifact(identifier, "live.m3u8")
        with manifest:
            lines = manifest.read(8192).decode("ascii").splitlines()
        segments = [line for line in lines if line and not line.startswith("#")]
        if not lines or lines[0] != "#EXTM3U" or not 2 <= len(segments) <= 6:
            return False
        if "#EXT-X-INDEPENDENT-SEGMENTS" not in lines:
            return False
        for part in segments:
            if not part.endswith(".ts"):
                return False
            stream, _ = artifact(identifier, part)
            stream.close()
        return True
    except (OSError, ValueError):
        return False
