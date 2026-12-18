"""Bounded, cancellable encoding and validation for private MP4 renditions."""

import hashlib
import json
import math
import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic
from typing import Any

from ..media.storage import MAX_SIZE

PROFILES = {360: 800, 480: 1400, 720: 2800, 1080: 5000}
FPS = 24
GOP = FPS * 2
TIME_LIMIT = 240
TOTAL_SIZE = 384 * 1024 * 1024
INPUT = ["-protocol_whitelist", "file,pipe", "-f", "mov", "-enable_drefs", "0"]
TEXT_SUBTITLES = {"mov_text", "subrip", "webvtt", "text", "ass", "ssa"}
Progress = Callable[[int], None]


def configured_heights() -> list[int]:
    values = os.getenv("STREAMX_RENDITION_HEIGHTS", "360,480,720,1080").split(",")
    heights = sorted({int(value) for value in values})
    if (
        not heights
        or len(values) > len(PROFILES)
        or not set(heights) <= PROFILES.keys()
    ):
        raise ValueError("Invalid rendition heights")
    return heights


def run(arguments: list[str], deadline: float, check: Callable[[], None]) -> bytes:
    check()
    if deadline <= monotonic():
        raise TimeoutError("Transcoding time budget exhausted")
    with (
        TemporaryFile() as output,
        subprocess.Popen(
            arguments,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.DEVNULL,
        ) as child,
    ):
        try:
            while True:
                try:
                    status = child.wait(
                        timeout=min(1, max(0.05, deadline - monotonic()))
                    )
                    break
                except subprocess.TimeoutExpired:
                    if monotonic() >= deadline:
                        raise TimeoutError(
                            "Transcoding time budget exhausted"
                        ) from None
                    check()
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
        check()
        if status:
            raise ValueError("FFmpeg could not process or validate the specimen")
        output.seek(0)
        payload = output.read(1_048_577)
        if len(payload) > 1_048_576:
            raise ValueError("Media metadata exceeds the inspection limit")
        return payload


def probe(
    path: Path, deadline: float, check: Callable[[], None]
) -> list[dict[str, Any]]:
    return list(
        json.loads(
            run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    *INPUT,
                    "-threads",
                    "2",
                    "-i",
                    str(path),
                    "-show_streams",
                    "-of",
                    "json",
                ],
                deadline,
                check,
            )
        )["streams"]
    )


def fingerprint(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def media_size(path: Path) -> int:
    size = path.stat().st_size
    if not 0 < size <= MAX_SIZE:
        raise ValueError("Rendition exceeds the output size limit")
    return size


def validate(
    path: Path,
    dimensions: tuple[int, int],
    duration: float,
    audios: int,
    subtitles: int,
    deadline: float,
    check: Callable[[], None],
) -> dict[str, object]:
    streams = probe(path, deadline, check)
    videos = [row for row in streams if row["codec_type"] == "video"]
    if len(videos) != 1:
        raise ValueError("Expected one video stream")
    video = videos[0]
    actual = float(video["duration"])
    if (
        (video["width"], video["height"]) != dimensions
        or video["codec_name"] != "h264"
        or video["pix_fmt"] != "yuv420p"
        or video["avg_frame_rate"] != "24/1"
        or abs(float(video["start_time"])) > 1 / FPS
        or abs(actual - duration) > 2 / FPS
        or [r["codec_name"] for r in streams if r["codec_type"] == "audio"]
        != ["aac"] * audios
        or [r["codec_name"] for r in streams if r["codec_type"] == "subtitle"]
        != ["mov_text"] * subtitles
        or any(
            abs(float(r["duration"]) - actual) > 0.15
            or abs(float(r["start_time"])) > 0.05
            for r in streams
            if r["codec_type"] == "audio"
        )
    ):
        raise ValueError("Rendition streams, dimensions or timeline failed validation")
    frames = json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                *INPUT,
                "-threads",
                "2",
                "-skip_frame",
                "nokey",
                "-select_streams",
                "v:0",
                "-show_frames",
                "-show_entries",
                "frame=best_effort_timestamp_time",
                "-of",
                "json",
                str(path),
            ],
            deadline,
            check,
        )
    )["frames"]
    keys = [float(frame["best_effort_timestamp_time"]) for frame in frames]
    expected = list(range(0, math.ceil(actual - 0.001), 2))
    if len(keys) != len(expected) or any(
        abs(key - want) > 0.005 for key, want in zip(keys, expected)
    ):
        raise ValueError("Rendition keyframes are misaligned")
    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-nostdin",
            *INPUT,
            "-threads",
            "2",
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-map",
            "0:a?",
            "-f",
            "null",
            "-",
        ],
        deadline,
        check,
    )
    return {
        "width": dimensions[0],
        "height": dimensions[1],
        "duration_ms": round(actual * 1000),
        "keyframes_ms": [round(key * 1000) for key in keys],
        "audio_tracks": audios,
        "subtitle_tracks": subtitles,
        "validated": True,
        "sha256": fingerprint(path),
        "size": media_size(path),
    }


def encode(
    source: Path, folder: Path, heights: list[int], progress: Progress
) -> dict[str, Any]:
    deadline = monotonic() + TIME_LIMIT
    current = 15

    def check() -> None:
        progress(current)

    try:
        streams = probe(source, deadline, check)
        video = next(
            row
            for row in streams
            if row["codec_type"] == "video"
            and not row.get("disposition", {}).get("attached_pic")
        )
        width, height = int(video["width"]), int(video["height"])
        duration = float(video["duration"])
        audio = [row for row in streams if row["codec_type"] == "audio"]
        subtitles = [
            row
            for row in streams
            if row["codec_type"] == "subtitle" and row["codec_name"] in TEXT_SUBTITLES
        ]
        rungs = [rung for rung in heights if rung in PROFILES and rung <= height]
        if (
            not rungs
            or not 2 <= width <= 3840
            or not 2 <= height <= 2160
            or not 0.125 <= duration <= 600
            or not 1 <= len(audio) <= 8
            or len(subtitles) > 8
            or video["codec_name"] != "h264"
            or any(row["codec_name"] != "aac" for row in audio)
            or video.get("sample_aspect_ratio") not in (None, "1:1", "N/A")
            or any(side.get("rotation", 0) for side in video.get("side_data_list", []))
        ):
            raise ValueError("Specimen is outside the supported rendition bounds")
    except (KeyError, TypeError, StopIteration) as exc:
        raise ValueError("Invalid source metadata") from exc

    maps = ["-map", f"0:{video['index']}"]
    for track in audio + subtitles:
        maps += ["-map", f"0:{track['index']}"]
    languages = []
    for tag, tracks in (("a", audio), ("s", subtitles)):
        for index, track in enumerate(tracks):
            language = track.get("tags", {}).get("language", "und")
            if re.fullmatch(r"[a-z]{3}", language):
                languages += [f"-metadata:s:{tag}:{index}", f"language={language}"]

    results: list[dict[str, object]] = []
    total = 0
    for index, rung in enumerate(rungs):
        current = 20 + index * 65 // len(rungs)
        check()
        target_width = max(2, (width * rung // height) // 2 * 2)
        path = folder / f"{rung}p.mp4"
        kbps = PROFILES[rung]
        run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-xerror",
                "-nostdin",
                "-filter_threads",
                "2",
                *INPUT,
                "-threads",
                "2",
                "-noautorotate",
                "-i",
                str(source),
                *maps,
                "-vf",
                f"fps={FPS}:start_time=0,scale={target_width}:{rung},setsar=1",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-preset",
                "veryfast",
                "-threads:v",
                "2",
                "-g",
                str(GOP),
                "-keyint_min",
                str(GOP),
                "-sc_threshold",
                "0",
                "-flags:v",
                "+cgop",
                "-bf",
                "0",
                "-b:v",
                f"{kbps}k",
                "-maxrate",
                f"{kbps * 6 // 5}k",
                "-bufsize",
                f"{kbps * 2}k",
                "-c:a",
                "aac",
                "-b:a",
                "96k",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-af",
                "aresample=async=1:first_pts=0,apad",
                "-c:s",
                "mov_text",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                *languages,
                "-t",
                str(duration),
                "-fs",
                str(MAX_SIZE),
                "-movflags",
                "+faststart",
                str(path),
            ],
            deadline,
            check,
        )
        result = validate(
            path,
            (target_width, rung),
            duration,
            len(audio),
            len(subtitles),
            deadline,
            check,
        )
        total += path.stat().st_size
        if total > TOTAL_SIZE:
            raise ValueError("Rendition set exceeds the storage budget")
        results.append({"name": path.name, "target_video_kbps": kbps, **result})

    current = 85
    thumb = folder / "thumbnail.jpg"
    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-nostdin",
            "-filter_threads",
            "2",
            *INPUT,
            "-threads",
            "2",
            "-noautorotate",
            "-i",
            str(source),
            "-map",
            f"0:{video['index']}",
            "-vf",
            "scale=min(iw\\,320):-2",
            "-frames:v",
            "1",
            "-threads:v",
            "1",
            "-update",
            "1",
            str(thumb),
        ],
        deadline,
        check,
    )
    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-nostdin",
            "-threads",
            "1",
            "-i",
            str(thumb),
            "-f",
            "null",
            "-",
        ],
        deadline,
        check,
    )
    return {
        "renditions": results,
        "thumbnail": {
            "name": thumb.name,
            "size": media_size(thumb),
            "sha256": fingerprint(thumb),
        },
        "skipped_subtitle_tracks": sum(
            row["codec_type"] == "subtitle" for row in streams
        )
        - len(subtitles),
    }
