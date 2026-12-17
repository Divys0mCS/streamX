"""Content-addressed local media and bounded single-range streaming."""

import os
import re
import stat
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO

from fastapi import Response
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

KEY = re.compile(r"[0-9a-f]{64}\.mp4")
MAX_SIZE = 128 * 1024 * 1024
CHUNK = 64 * 1024


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        public = Path(__file__).resolve().parents[3] / "web/public"
        if self.root.is_relative_to(public.resolve()) or self.root == Path(
            self.root.anchor
        ):
            raise ValueError("Media root must be private and dedicated")

    @classmethod
    def configured(cls) -> "LocalStorage":
        raw = os.environ.get("STREAMX_MEDIA_ROOT")
        if not raw:
            raise FileNotFoundError("Media root is not configured")
        return cls(Path(raw))

    def path(self, key: str) -> Path:
        if not KEY.fullmatch(key):
            raise ValueError("Invalid media storage key")
        return self.root / key

    def open(self, key: str) -> tuple[BinaryIO, int]:
        path = self.path(key)
        if path.is_symlink():
            raise ValueError("Symbolic media reference")
        fd = os.open(
            path,
            os.O_RDONLY
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0)
            | getattr(os, "O_BINARY", 0),
        )
        file = os.fdopen(fd, "rb")
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_SIZE:
            file.close()
            raise ValueError("Invalid media object")
        return file, info.st_size

    def size(self, key: str) -> int:
        file, size = self.open(key)
        file.close()
        return size


def byte_range(header: str | None, size: int) -> tuple[int, int] | None:
    if header is None:
        return None
    match = re.fullmatch(r"bytes=([0-9]{0,18})-([0-9]{0,18})", header)
    if not match or (not match[1] and not match[2]):
        raise ValueError("Expected one byte range")
    if not match[1]:
        suffix = int(match[2])
        if suffix < 1:
            raise ValueError("Invalid suffix")
        return max(0, size - suffix), size - 1
    first = int(match[1])
    last = min(int(match[2]), size - 1) if match[2] else size - 1
    if first >= size or last < first:
        raise ValueError("Unsatisfiable range")
    return first, last


class FileStream(StreamingResponse):
    def __init__(
        self,
        file: BinaryIO,
        first: int,
        length: int,
        status: int,
        headers: dict[str, str],
        content_type: str,
    ) -> None:
        self.file = file
        super().__init__(
            self.chunks(first, length),
            status_code=status,
            headers=headers,
            media_type=content_type,
        )

    def chunks(self, first: int, remaining: int) -> Iterator[bytes]:
        self.file.seek(first)
        while remaining:
            data = self.file.read(min(CHUNK, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.file.close()


def deliver(
    file: BinaryIO,
    size: int,
    range_value: str | None,
    head: bool,
    content_type: str = "video/mp4",
) -> Response:
    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }
    try:
        span = byte_range(range_value, size)
    except ValueError:
        file.close()
        return Response(
            status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"}
        )
    first, last = span or (0, size - 1)
    length = last - first + 1
    headers["Content-Length"] = str(length)
    if span:
        headers["Content-Range"] = f"bytes {first}-{last}/{size}"
    status = 206 if span else 200
    if head:
        file.close()
        return Response(status_code=status, headers=headers, media_type=content_type)
    return FileStream(file, first, length, status, headers, content_type)
