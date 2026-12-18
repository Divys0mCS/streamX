"""Package validated, aligned MP4 tracks into a private HLS VOD package."""

import math
import re
import shutil
from collections.abc import Callable
from pathlib import Path
from time import monotonic
from typing import Any

from ..media.adaptive import MASTER, MAX_ARTIFACT_SIZE, MAX_ARTIFACTS, OBJECT
from .transcode import INPUT, probe, run

TIME_LIMIT = 120
LANGUAGES = {
    "eng": "en",
    "spa": "es",
    "fra": "fr",
    "deu": "de",
    "ita": "it",
    "jpn": "ja",
}


def playlist(folder: Path, track: str) -> list[float]:
    lines = (folder / f"{track}.m3u8").read_text(encoding="ascii").splitlines()
    if (
        not lines
        or lines[0] != "#EXTM3U"
        or lines[-1] != "#EXT-X-ENDLIST"
        or "#EXT-X-PLAYLIST-TYPE:VOD" not in lines
        or "#EXT-X-MEDIA-SEQUENCE:0" not in lines
        or f'#EXT-X-MAP:URI="{track}-init.mp4"' not in lines
        or not (folder / f"{track}-init.mp4").is_file()
    ):
        raise ValueError("Invalid HLS variant playlist")
    target = next(
        (
            line.split(":")[1]
            for line in lines
            if line.startswith("#EXT-X-TARGETDURATION:")
        ),
        "",
    )
    if not target.isdigit() or int(target) not in range(1, 4):
        raise ValueError("Invalid HLS target duration")
    durations: list[float] = []
    for i, line in enumerate(lines[1:], 1):
        if line.startswith("#EXTINF:"):
            match = re.fullmatch(r"#EXTINF:([0-9]+(?:\.[0-9]+)?),", line)
            name = f"{track}-{len(durations):04d}.m4s"
            if not match or lines[i + 1] != name or not (folder / name).is_file():
                raise ValueError("Invalid HLS segment reference")
            duration = float(match[1])
            if not 0 < duration <= 2.1 or math.floor(duration + 0.5) > int(target):
                raise ValueError("Invalid HLS segment duration")
            durations.append(duration)
        elif not line.startswith("#") and not lines[i - 1].startswith("#EXTINF:"):
            raise ValueError("Unexpected HLS URI")
    if not 1 <= len(durations) <= 301:
        raise ValueError("Invalid HLS segment count")
    return durations


def decode_track(
    folder: Path, track: str, count: int, deadline: float, check: Callable[[], None]
) -> None:
    # Decode the exact published bytes, not the input rendition.
    joined = folder / ".decode.mp4"
    try:
        with joined.open("wb") as output:
            names = [
                f"{track}-init.mp4",
                *(f"{track}-{i:04d}.m4s" for i in range(count)),
            ]
            total = 0
            for name in names:
                check()
                path = folder / name
                size = path.stat().st_size
                total += size
                if not 0 < size <= MAX_ARTIFACT_SIZE or total > 192 * 1024 * 1024:
                    raise ValueError("HLS track exceeds validation limits")
                with path.open("rb") as stream:
                    shutil.copyfileobj(stream, output, length=256 * 1024)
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
                str(joined),
                "-f",
                "null",
                "-",
            ],
            deadline,
            check,
        )
    finally:
        joined.unlink(missing_ok=True)


def package_track(
    source: Path,
    folder: Path,
    track: str,
    stream: str,
    deadline: float,
    check: Callable[[], None],
) -> list[float]:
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
            str(source),
            "-map",
            f"0:{stream}",
            "-c",
            "copy",
            "-f",
            "hls",
            "-hls_segment_type",
            "fmp4",
            "-hls_time",
            "2",
            "-hls_playlist_type",
            "vod",
            "-start_number",
            "0",
            "-hls_fmp4_init_filename",
            f"{track}-init.mp4",
            "-hls_segment_filename",
            str(folder / f"{track}-%04d.m4s"),
            str(folder / f"{track}.m3u8"),
        ],
        deadline,
        check,
    )
    durations = playlist(folder, track)
    decode_track(folder, track, len(durations), deadline, check)
    return durations


def language(stream: dict[str, Any], index: int) -> tuple[str, str]:
    value = stream.get("tags", {}).get("language", "und")
    tag = LANGUAGES.get(value, value) if re.fullmatch(r"[a-z]{2,3}", value) else "und"
    return tag, f"{tag.upper()} · {index + 1}"


def peak(folder: Path, track: str, durations: list[float]) -> int:
    return math.ceil(
        max(
            (folder / f"{track}-{index:04d}.m4s").stat().st_size * 8 / length
            for index, length in enumerate(durations)
        )
    )


def avc_codec(path: Path, deadline: float, check: Callable[[], None]) -> str:
    raw = run(
        [
            "ffprobe",
            "-v",
            "error",
            *INPUT,
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=extradata",
            "-show_data",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        deadline,
        check,
    )
    match = re.search(rb"00000000:\s+01([0-9a-f]{2})\s+([0-9a-f]{4})", raw)
    if not match:
        raise ValueError("HLS video codec could not be identified")
    return "avc1." + (match[1] + match[2]).decode("ascii")


def package(
    root: Path, rows: list[dict[str, Any]], check: Callable[[], None]
) -> dict[str, Any]:
    folder = root / "hls"
    folder.mkdir(mode=0o700)
    deadline = monotonic() + TIME_LIMIT
    master = ["#EXTM3U", "#EXT-X-VERSION:7", "#EXT-X-INDEPENDENT-SEGMENTS"]
    first = root / rows[0]["name"]
    streams = probe(first, deadline, check)
    audios = [row for row in streams if row["codec_type"] == "audio"]
    subtitles = [row for row in streams if row["codec_type"] == "subtitle"]
    audio_schedules = []
    audio_peak = 0
    for index, row in enumerate(audios):
        track = f"a{index}"
        durations = package_track(first, folder, track, f"a:{index}", deadline, check)
        audio_schedules.append(durations)
        audio_peak = max(audio_peak, peak(folder, track, durations))
        tag, label = language(row, index)
        default = "YES" if index == 0 else "NO"
        master.append(
            f'#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",NAME="{label}",LANGUAGE="{tag}",DEFAULT={default},AUTOSELECT=YES,URI="{track}.m3u8"'
        )
    duration = rows[0]["duration_ms"] / 1000
    for index, row in enumerate(subtitles):
        track = f"s{index}"
        result = run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-xerror",
                "-nostdin",
                *INPUT,
                "-i",
                str(first),
                "-map",
                f"0:s:{index}",
                "-c:s",
                "webvtt",
                "-f",
                "webvtt",
                "-",
            ],
            deadline,
            check,
        )
        text = result.decode("utf-8")
        if not text.startswith("WEBVTT"):
            raise ValueError("Invalid HLS subtitle track")
        (folder / f"{track}.vtt").write_text(
            text.replace(
                "WEBVTT", "WEBVTT\nX-TIMESTAMP-MAP=LOCAL:00:00:00.000,MPEGTS:0", 1
            ),
            encoding="utf-8",
        )
        (folder / f"{track}.m3u8").write_text(
            f"#EXTM3U\n#EXT-X-VERSION:7\n#EXT-X-TARGETDURATION:{math.ceil(duration)}\n"
            f"#EXT-X-MEDIA-SEQUENCE:0\n#EXT-X-PLAYLIST-TYPE:VOD\n#EXTINF:{duration:.6f},\n{track}.vtt\n#EXT-X-ENDLIST\n",
            encoding="ascii",
        )
        tag, label = language(row, index)
        master.append(
            f'#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="{label}",LANGUAGE="{tag}",DEFAULT=NO,AUTOSELECT=YES,URI="{track}.m3u8"'
        )

    schedule: list[float] | None = None
    for row in rows:
        track = f"v{row['height']}"
        sample = root / row["name"]
        current = package_track(sample, folder, track, "v:0", deadline, check)
        if schedule is None:
            schedule = current
        if current != schedule or abs(sum(current) - duration) > 0.05:
            raise ValueError("HLS variant boundaries are not aligned")
        cursor = 0.0
        for start, length in zip(row["keyframes_ms"], current, strict=True):
            if abs(cursor - start / 1000) > 0.005:
                raise ValueError("HLS segment is not on a validated keyframe")
            cursor += length
        codec = avc_codec(sample, deadline, check)
        codecs = f"{codec},mp4a.40.2"
        extra = ',SUBTITLES="subs"' if subtitles else ""
        master.extend(
            [
                f"#EXT-X-STREAM-INF:BANDWIDTH={peak(folder, track, current) + audio_peak},"
                f'RESOLUTION={row["width"]}x{row["height"]},FRAME-RATE=24.000,CODECS="{codecs}",AUDIO="audio"{extra}',
                f"{track}.m3u8",
            ]
        )
    if any(
        abs(sum(audio) - duration) > 0.10
        or any(
            abs(sum(audio[:i]) - sum((schedule or [])[:i])) > 0.05
            for i in range(1, min(len(audio), len(schedule or [])))
        )
        for audio in audio_schedules
    ):
        raise ValueError("HLS audio timeline does not match video")
    (folder / MASTER).write_text("\n".join(master) + "\n", encoding="utf-8")
    objects = {path.name: path.stat().st_size for path in folder.iterdir()}
    if (
        len(objects) > MAX_ARTIFACTS
        or any(
            not OBJECT.fullmatch(name) or not 0 < size <= MAX_ARTIFACT_SIZE
            for name, size in objects.items()
        )
        or sum(objects.values()) > 384 * 1024 * 1024
    ):
        raise ValueError("HLS package exceeds storage limits")
    return {
        "objects": objects,
        "segments": len(schedule or []),
        "video_tracks": len(rows),
        "audio_tracks": len(audios),
        "subtitle_tracks": len(subtitles),
    }
