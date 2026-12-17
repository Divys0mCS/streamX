"""Inspect and decode trusted operator files with bounded subprocesses."""

import json
import subprocess
from pathlib import Path
from typing import Any

from .storage import MAX_SIZE


def inspect_mp4(path: Path) -> dict[str, Any]:
    size = path.stat().st_size
    if not 0 < size <= MAX_SIZE:
        raise ValueError("Media file exceeds local bounds")
    flags = ["-protocol_whitelist", "file,pipe", "-f", "mov", "-enable_drefs", "0"]
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                *flags,
                "-i",
                str(path),
                "-show_format",
                "-show_streams",
                "-of",
                "json",
            ],
            capture_output=True,
            check=True,
            timeout=12,
        )
        info = json.loads(result.stdout)
        streams = info["streams"]
        video = next(
            s
            for s in streams
            if s["codec_type"] == "video"
            and not s.get("disposition", {}).get("attached_pic")
        )
        audios = [s for s in streams if s["codec_type"] == "audio"]
        duration = float(info["format"]["duration"])
        if (
            "mp4" not in info["format"]["format_name"].split(",")
            or video["codec_name"] != "h264"
            or not audios
            or any(s["codec_name"] != "aac" for s in audios)
            or not 0 < duration <= 3600
            or not (1 <= video["width"] <= 3840 and 1 <= video["height"] <= 2160)
        ):
            raise ValueError("Expected a bounded H.264/AAC MP4")
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-xerror",
                "-nostdin",
                *flags,
                "-threads",
                "2",
                "-i",
                str(path),
                "-t",
                "120",
                "-map",
                "0:v",
                "-map",
                "0:a",
                "-f",
                "null",
                "-",
            ],
            capture_output=True,
            check=True,
            timeout=35,
        )
    except (subprocess.SubprocessError, KeyError, TypeError, StopIteration) as exc:
        raise ValueError("Media inspection or decode failed") from exc
    return {
        "duration_ms": round(duration * 1000),
        "width": video["width"],
        "height": video["height"],
        "size": size,
        "tracks": streams,
    }
