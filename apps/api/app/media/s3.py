"""Private S3-compatible object storage for authorized ingest and MP4 delivery."""

import base64
import os
import re
from collections.abc import Iterator
from importlib import import_module
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import Response
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from .adaptive import OBJECT, content_type
from .storage import CHUNK, KEY, MAX_SIZE, byte_range


class StorageError(OSError):
    pass


class S3Storage:
    def __init__(self) -> None:
        self.bucket = os.getenv("STREAMX_S3_BUCKET", "")
        endpoint = os.getenv("STREAMX_S3_ENDPOINT") or None
        if not self.bucket:
            raise ValueError("Private object storage is not configured")
        if endpoint:
            url = urlsplit(endpoint)
            if (
                not url.hostname
                or url.username
                or url.password
                or url.path not in {"", "/"}
                or url.query
                or url.fragment
                or (
                    url.scheme != "https"
                    and not (
                        url.scheme == "http"
                        and url.hostname in {"127.0.0.1", "localhost", "::1"}
                    )
                )
            ):
                raise ValueError("Object endpoint requires HTTPS or local HTTP")
        config = import_module("botocore.config").Config(
            connect_timeout=3,
            read_timeout=8,
            retries={"total_max_attempts": 2},
            s3={"addressing_style": "path"},
            ignore_configured_endpoint_urls=True,
        )
        access, secret = (
            os.getenv("STREAMX_S3_ACCESS_KEY"),
            os.getenv("STREAMX_S3_SECRET_KEY"),
        )
        if not access or not secret:
            raise ValueError("Dedicated object storage credentials are required")
        session = import_module("botocore.session").Session(
            session_vars={
                "profile": (None, None, None, None),
                "config_file": (None, None, os.devnull, None),
                "credentials_file": (None, None, os.devnull, None),
            }
        )
        self.client: Any = session.create_client(
            "s3",
            endpoint_url=endpoint,
            region_name=os.getenv("STREAMX_S3_REGION", "us-east-1"),
            aws_access_key_id=access,
            aws_secret_access_key=secret,
            config=config,
        )

    def call(self, operation: str, **kwargs: Any) -> dict[str, Any]:
        errors = import_module("botocore.exceptions")
        try:
            result: dict[str, Any] = getattr(self.client, operation)(**kwargs)
            return result
        except (errors.ClientError, errors.BotoCoreError):
            raise StorageError("Private object storage failed") from None

    @staticmethod
    def key(name: str, area: str) -> str:
        if area == "adaptive":
            token, _, item = name.partition("/")
            if re.fullmatch(r"[a-f0-9]{32}", token) and OBJECT.fullmatch(item):
                return f"streamx/renditions/{token}/hls/{item}"
            raise ValueError("Invalid adaptive object key")
        if area == "renditions" and re.fullmatch(
            r"[a-f0-9]{32}/(?:(?:360|480|720|1080)p\.mp4|thumbnail\.jpg)", name
        ):
            return f"streamx/{area}/{name}"
        if area not in {"raw", "packaged"} or not KEY.fullmatch(name):
            raise ValueError("Invalid private object key")
        return f"streamx/{area}/{name}"

    def put(
        self, name: str, file: Path, checksum: str, *, area: str = "packaged"
    ) -> None:
        size = file.stat().st_size
        if not 0 < size <= MAX_SIZE:
            raise ValueError("Invalid private object size")
        with file.open("rb") as body:
            self.call(
                "put_object",
                Bucket=self.bucket,
                Key=self.key(name, area),
                Body=body,
                ContentLength=size,
                ContentType=content_type(name.rsplit("/", 1)[-1])
                if area == "adaptive"
                else ("image/jpeg" if name.endswith(".jpg") else "video/mp4"),
                IfNoneMatch="*",
                ChecksumSHA256=base64.b64encode(bytes.fromhex(checksum)).decode(),
            )

    def delete(self, name: str, *, area: str = "packaged") -> None:
        self.call("delete_object", Bucket=self.bucket, Key=self.key(name, area))

    def discard_adaptive(self, token: str) -> None:
        prefix = self.key(f"{token}/master.m3u8", "adaptive").removesuffix(
            "master.m3u8"
        )
        for _ in range(8):
            response = self.call(
                "list_objects_v2", Bucket=self.bucket, Prefix=prefix, MaxKeys=500
            )
            keys = response.get("Contents", [])
            if not keys:
                return
            if any(
                not entry["Key"].startswith(prefix)
                or not OBJECT.fullmatch(entry["Key"][len(prefix) :])
                for entry in keys
            ):
                raise StorageError("Unexpected adaptive object key")
            deleted = self.call(
                "delete_objects",
                Bucket=self.bucket,
                Delete={
                    "Objects": [{"Key": entry["Key"]} for entry in keys],
                    "Quiet": True,
                },
            )
            if deleted.get("Errors"):
                raise StorageError("Could not delete adaptive objects")
            if not response.get("IsTruncated"):
                return
        raise StorageError("Adaptive cleanup page limit exceeded")

    def size(self, name: str, *, area: str = "packaged") -> int:
        result = self.call("head_object", Bucket=self.bucket, Key=self.key(name, area))
        size = int(result["ContentLength"])
        if not 0 < size <= MAX_SIZE:
            raise ValueError("Invalid private object size")
        return size

    def deliver(
        self,
        name: str,
        header: str | None,
        head: bool,
        *,
        area: str = "packaged",
        expected_size: int | None = None,
    ) -> Response:
        size = (
            self.size(name, area=area)
            if expected_size is None or head
            else expected_size
        )
        if expected_size is not None and size != expected_size:
            raise StorageError("Private object size changed")
        mime = (
            content_type(name.rsplit("/", 1)[-1]) if area == "adaptive" else "video/mp4"
        )
        headers = {
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        }
        try:
            span = byte_range(header, size)
        except ValueError:
            return Response(
                status_code=416, headers={**headers, "Content-Range": f"bytes */{size}"}
            )
        start, end = span or (0, size - 1)
        length = end - start + 1
        headers["Content-Length"] = str(length)
        if span:
            headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        status = 206 if span else 200
        if head:
            return Response(status_code=status, headers=headers, media_type=mime)
        args = {"Range": f"bytes={start}-{end}"} if span else {}
        result = self.call(
            "get_object", Bucket=self.bucket, Key=self.key(name, area), **args
        )
        stream = result["Body"]
        if result["ContentLength"] != length or (
            span and result.get("ContentRange") != headers["Content-Range"]
        ):
            stream.close()
            raise OSError("Object response disagrees with the requested span")
        return ObjectResponse(stream, length, status, headers, mime)


class ObjectResponse(StreamingResponse):
    def __init__(
        self, stream: Any, length: int, status: int, headers: dict[str, str], mime: str
    ) -> None:
        self.stream = stream
        super().__init__(
            self.chunks(length),
            status_code=status,
            headers=headers,
            media_type=mime,
        )

    def chunks(self, remaining: int) -> Iterator[bytes]:
        while remaining:
            chunk = self.stream.read(min(CHUNK, remaining))
            if not chunk:
                raise OSError("Incomplete private object")
            remaining -= len(chunk)
            yield chunk

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.stream.close()
