"""Bounded single-rendition H.264/AAC VOD packaging and playback objects."""

import hashlib
import json
import os
import re
import stat
import subprocess
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO

from fastapi import Response

from .storage import MAX_SIZE, deliver

MANIFEST = "index.m3u8"
SEGMENT = re.compile(r"part[0-9]{4}\.ts")
MAX_SEGMENT = 8 * 1024 * 1024
MAX_SEGMENTS = 1800
MAX_MANIFEST = 128 * 1024
HLS_MIME = "application/vnd.apple.mpegurl"
PROFILE = hashlib.sha256(b"streamx-hls-vod-h264-aac-24fps-2s-v1").hexdigest()[:32]


def open_object(folder: Path, name: str) -> tuple[BinaryIO, int]:
    if name == MANIFEST:
        limit = MAX_MANIFEST
    elif SEGMENT.fullmatch(name):
        limit = MAX_SEGMENT
    else:
        raise ValueError("Unknown HLS object")
    path = folder / name
    if folder.is_symlink() or path.is_symlink():
        raise ValueError("Invalid HLS object")
    fd = os.open(
        path,
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0),
    )
    file = os.fdopen(fd, "rb")
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
        file.close()
        raise ValueError("Invalid HLS object")
    return file, info.st_size


def read_manifest(folder: Path) -> tuple[bytes, list[tuple[str, float]]]:
    file, size = open_object(folder, MANIFEST)
    with file:
        payload = file.read(size)
    lines = payload.decode("ascii").splitlines()
    if (
        len(lines) < 9
        or lines[:2] != ["#EXTM3U", "#EXT-X-VERSION:6"]
        or lines[2] != "#EXT-X-TARGETDURATION:2"
        or lines[3:6]
        != [
            "#EXT-X-MEDIA-SEQUENCE:0",
            "#EXT-X-PLAYLIST-TYPE:VOD",
            "#EXT-X-INDEPENDENT-SEGMENTS",
        ]
        or lines[-1] != "#EXT-X-ENDLIST"
        or (len(lines) - 7) % 2
        or (len(lines) - 7) // 2 > MAX_SEGMENTS
    ):
        raise ValueError("Unexpected VOD playlist")
    segments = []
    for i, start in enumerate(range(6, len(lines) - 1, 2)):
        name = f"part{i:04}.ts"
        match = re.fullmatch(r"#EXTINF:([0-2]\.\d{6}),", lines[start])
        if not match or lines[start + 1] != name:
            raise ValueError("Invalid HLS segment reference")
        duration = float(match[1])
        if not 0 < duration <= 2 or (start != len(lines) - 3 and duration != 2):
            raise ValueError("Invalid HLS segment duration")
        segments.append((name, duration))
    return payload, segments


def playlist(folder: Path) -> list[tuple[str, float]]:
    return read_manifest(folder)[1]


def deliver_hls(
    folder: Path, name: str, range_value: str | None, head: bool
) -> Response:
    payload, segments = read_manifest(folder)
    if name == MANIFEST:
        return deliver(BytesIO(payload), len(payload), range_value, head, HLS_MIME)
    if not any(segment == name for segment, _ in segments):
        raise ValueError("Unknown HLS segment")
    stream, size = open_object(folder, name)
    return deliver(stream, size, range_value, head, "video/mp2t")


def run(command: list[str], folder: Path, timeout: int) -> bytes:
    try:
        return subprocess.run(
            command, cwd=folder, capture_output=True, check=True, timeout=timeout
        ).stdout
    except subprocess.SubprocessError as exc:
        raise ValueError(f"{command[0]} could not validate or package HLS") from exc


def verify(folder: Path, expected_seconds: float) -> None:
    segments = playlist(folder)
    if abs(sum(length for _, length in segments) - expected_seconds) > 0.2:
        raise ValueError("Playlist duration disagrees with the authorized source")
    if {path.name for path in folder.iterdir()} != {
        MANIFEST,
        *(n for n, _ in segments),
    }:
        raise ValueError("Unexpected HLS package contents")
    total = 0
    for name, duration in segments:
        file, size = open_object(folder, name)
        file.close()
        total += size
        if total > MAX_SIZE:
            raise ValueError("HLS package exceeds storage limit")
        source = ["-protocol_whitelist", "file", "-f", "mpegts", "-threads", "2"]
        data = json.loads(
            run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    *source,
                    "-i",
                    name,
                    "-count_frames",
                    "-show_entries",
                    "stream=codec_name,nb_read_frames,sample_rate",
                    "-of",
                    "json",
                ],
                folder,
                10,
            )
        )
        if (
            [s["codec_name"] for s in data["streams"]] != ["h264", "aac"]
            or abs(int(data["streams"][0]["nb_read_frames"]) / 24 - duration) > 0.05
            or data["streams"][1]["sample_rate"] != "48000"
            or abs(int(data["streams"][1]["nb_read_frames"]) * 1024 / 48000 - duration)
            > 0.25
        ):
            raise ValueError(
                "HLS segment streams or durations do not match the playlist"
            )
        flags = run(
            [
                "ffprobe",
                "-v",
                "error",
                *source,
                "-i",
                name,
                "-select_streams",
                "v:0",
                "-read_intervals",
                "%+#1",
                "-show_entries",
                "packet=flags",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
            ],
            folder,
            10,
        ).strip()
        if not flags.startswith(b"K"):
            raise ValueError("HLS segment does not start with a keyframe")
        run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-xerror",
                "-err_detect",
                "explode",
                *source,
                "-i",
                name,
                "-map",
                "0:v:0",
                "-map",
                "0:a:0",
                "-f",
                "null",
                "-",
            ],
            folder,
            15,
        )


def package(specimen: Path, destination: Path, duration: float) -> None:
    """Publish only a verified complete package. The containing root is operator-owned."""
    if destination.is_symlink():
        raise ValueError("Invalid HLS package path")
    if destination.exists():
        verify(destination, duration)
        return
    with TemporaryDirectory(prefix=".hls-", dir=destination.parent) as staging:
        folder = Path(staging) / "package"
        folder.mkdir()
        run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-xerror",
                "-protocol_whitelist",
                "file",
                "-f",
                "mov",
                "-enable_drefs",
                "0",
                "-threads",
                "2",
                "-i",
                str(specimen.resolve()),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0",
                "-vf",
                "fps=24,scale=w='min(iw,1280)':h=-2",
                "-pix_fmt",
                "yuv420p",
                "-c:v",
                "libx264",
                "-threads:v",
                "2",
                "-preset",
                "veryfast",
                "-g",
                "48",
                "-sc_threshold",
                "0",
                "-flags:v",
                "+cgop",
                "-c:a",
                "aac",
                "-ar",
                "48000",
                "-b:a",
                "96k",
                "-f",
                "hls",
                "-hls_time",
                "2",
                "-hls_playlist_type",
                "vod",
                "-hls_flags",
                "independent_segments",
                "-hls_segment_filename",
                "part%04d.ts",
                MANIFEST,
            ],
            folder,
            600,
        )
        verify(folder, duration)
        try:
            folder.rename(destination)
        except OSError:
            if destination.is_symlink() or not destination.is_dir():
                raise
            verify(destination, duration)
