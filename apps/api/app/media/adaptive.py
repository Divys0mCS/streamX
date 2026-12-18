"""Allowlisted private HLS objects shared by packaging and delivery."""

import os
import re
import stat
from pathlib import Path

from fastapi import Response

from .storage import deliver

MASTER = "master.m3u8"
TRACK = r"(?:v(?:360|480|720|1080)|a[0-7])"
OBJECT = re.compile(
    rf"(?:master\.m3u8|(?:{TRACK}|s[0-7])\.m3u8|{TRACK}-init\.mp4|{TRACK}-[0-9]{{4}}\.m4s|s[0-7]\.vtt)"
)
MAX_ARTIFACTS = 3700
MAX_ARTIFACT_SIZE = 8 * 1024 * 1024


def content_type(name: str) -> str:
    if not OBJECT.fullmatch(name):
        raise ValueError("Unknown private HLS object")
    if name.endswith(".m3u8"):
        return "application/vnd.apple.mpegurl"
    if name.endswith(".vtt"):
        return "text/vtt"
    return "audio/mp4" if name.startswith("a") else "video/mp4"


def local_object(
    folder: Path,
    name: str,
    size: int,
    header: str | None,
    head: bool,
) -> Response:
    mime = content_type(name)
    if any(part.is_symlink() for part in (folder, folder.parent, folder.parent.parent)):
        raise ValueError("Unknown private HLS storage")
    descriptor = os.open(
        folder / name,
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0),
    )
    file = os.fdopen(descriptor, "rb")
    info = os.fstat(descriptor)
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_size != size
        or not 0 < size <= MAX_ARTIFACT_SIZE
    ):
        file.close()
        raise ValueError("Private HLS object is invalid")
    return deliver(file, size, header, head, mime)
