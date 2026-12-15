"""Small local MP4 utilities for the synthetic streamX lab."""

import json
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Any

FPS = 24
SECONDS = 6
GOP = 48
SIZES = {1080: 1920, 720: 1280, 480: 854}
FFMPEG = ["ffmpeg", "-v", "error", "-nostdin", "-n", "-filter_threads", "2"]
INPUT = ["-protocol_whitelist", "file", "-f", "mov", "-threads", "2", "-i"]
MAP = ["-map", "0:v:0", "-map", "0:a:0"]
VIDEO = [
    "-c:v",
    "libx264",
    "-threads:v",
    "2",
    "-pix_fmt",
    "yuv420p",
    "-g",
    str(GOP),
    "-sc_threshold",
    "0",
]


class MediaError(Exception):
    """A tool failed or a file didn't match the lab contract."""


def run(args: list[str]) -> str:
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=90,
            check=True,
        )
    except subprocess.TimeoutExpired as exc:
        raise MediaError(f"{args[0]} exceeded 90 seconds") from exc
    except subprocess.CalledProcessError as exc:
        raise MediaError(f"{args[0]} failed: {exc.stderr[-500:]}") from exc
    except OSError as exc:
        raise MediaError(f"Cannot start {args[0]}: {exc}") from exc
    if result.stderr.strip():
        raise MediaError(f"{args[0]} reported errors: {result.stderr[-500:]}")
    return result.stdout


def local(path: Path) -> str:
    if (
        path.is_symlink()
        or not path.is_file()
        or not 0 < path.stat().st_size <= 64 * 1024**2
    ):
        raise MediaError("Expected a nonempty local file up to 64 MiB")
    return str(path.resolve())


def generate(output: Path) -> None:
    run(
        [
            *FFMPEG,
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size=1920x1080:rate={FPS}",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000",
            "-t",
            str(SECONDS),
            *VIDEO,
            "-preset",
            "ultrafast",
            "-crf",
            "0",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            str(output.resolve()),
        ]
    )


def command(
    source: Path,
    output: Path,
    height: int,
    *,
    crf: int | None = None,
    kbps: int | None = None,
) -> list[str]:
    if height not in SIZES or (crf is None) == (kbps is None):
        raise ValueError("Choose a supported height and exactly one rate control")
    if crf is not None and 0 <= crf <= 51:
        rate = ["-crf", str(crf)]
    elif kbps is not None and 1 <= kbps <= 20000:
        rate = ["-b:v", f"{kbps}k"]
    else:
        raise ValueError("Rate outside lab limits")
    return [
        *FFMPEG,
        *INPUT,
        local(source),
        *MAP,
        "-t",
        str(SECONDS),
        "-vf",
        f"scale={SIZES[height]}:{height},setsar=1",
        *VIDEO,
        "-preset",
        "veryfast",
        *rate,
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(output.resolve()),
    ]


def transcode(
    source: Path,
    output: Path,
    height: int,
    *,
    crf: int | None = None,
    kbps: int | None = None,
) -> None:
    run(command(source, output, height, crf=crf, kbps=kbps))


def inspect_media(path: Path) -> dict[str, Any]:
    raw = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_format",
            "-show_streams",
            "-show_frames",
            "-show_entries",
            "frame=media_type,key_frame,best_effort_timestamp_time",
            "-of",
            "json",
            *INPUT,
            local(path),
        ]
    )
    try:
        probe = json.loads(raw)
        fmt = probe["format"]
        streams = {s["codec_type"]: s for s in probe["streams"]}
        v, a = streams["video"], streams["audio"]
        frames = [f for f in probe["frames"] if f["media_type"] == "video"]
        keys = [i for i, f in enumerate(frames) if f["key_frame"]]
        return dict(
            container=fmt["format_name"],
            brand=fmt["tags"]["major_brand"],
            streams=len(probe["streams"]),
            video=v["codec_name"],
            audio=a["codec_name"],
            width=v["width"],
            height=v["height"],
            fps=float(Fraction(v["avg_frame_rate"])),
            duration=float(fmt["duration"]),
            video_seconds=float(v["duration"]),
            audio_seconds=float(a["duration"]),
            sample_rate=int(a["sample_rate"]),
            bytes=int(fmt["size"]),
            total_bps=int(fmt["bit_rate"]),
            video_bps=int(v["bit_rate"]),
            audio_bps=int(a["bit_rate"]),
            frames=len(frames),
            keyframes=keys,
            key_seconds=[float(frames[i]["best_effort_timestamp_time"]) for i in keys],
            gop_frames=[
                end - start for start, end in zip(keys, keys[1:] + [len(frames)])
            ],
        )
    except (ValueError, KeyError, TypeError, ZeroDivisionError) as exc:
        raise MediaError("Incomplete or invalid FFprobe metadata") from exc


def validate(path: Path, height: int) -> dict[str, Any]:
    info = inspect_media(path)
    expected = dict(
        brand="isom",
        streams=2,
        video="h264",
        audio="aac",
        width=SIZES[height],
        height=height,
        fps=FPS,
        frames=FPS * SECONDS,
        sample_rate=48000,
        keyframes=list(range(0, FPS * SECONDS, GOP)),
    )
    for field, value in expected.items():
        if info[field] != value:
            raise MediaError(
                f"{path.name}: expected {field}={value}, got {info[field]}"
            )
    for field in ("duration", "video_seconds", "audio_seconds"):
        if not abs(info[field] - SECONDS) <= 0.05:
            raise MediaError(f"{path.name}: unexpected {field}")
    run([*FFMPEG, "-xerror", *INPUT, local(path), *MAP, "-f", "null", "-"])
    return info
