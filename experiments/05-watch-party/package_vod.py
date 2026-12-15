"""Generate and verify the exact VOD profile used in this lab."""

import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "output"
PLAYLIST = "index.m3u8"
SEGMENTS = tuple(f"part{i:02}.ts" for i in range(30))
FPS = 24
SECONDS = 2
GOP = FPS * SECONDS
LIMIT = 4 * 1024**2


def run(*args: str, folder: Path) -> str:
    try:
        result = subprocess.run(
            args,
            cwd=folder,
            env={**os.environ, "XDG_CACHE_HOME": str(folder)},
            timeout=60,
            capture_output=True,
            text=True,
            errors="replace",
            check=True,
        )
    except subprocess.CalledProcessError as error:
        raise ValueError(f"{args[0]} failed: {error.stderr[-500:]}") from error
    except subprocess.TimeoutExpired as error:
        raise ValueError(f"{args[0]} timed out") from error
    if result.stderr.strip():
        raise ValueError(result.stderr[-500:])
    return result.stdout


def generate(folder: Path) -> None:
    run(
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-n",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size=640x360:rate={FPS}",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:sample_rate=48000",
        "-t",
        str(SECONDS * len(SEGMENTS)),
        "-vf",
        r"drawtext=font=monospace:text='%{pts\:hms}':fontsize=42:fontcolor=white:box=1:boxcolor=black@0.85:boxborderw=14:x=(w-tw)/2:y=(h-th)/2",
        "-c:v",
        "libx264",
        "-threads:v",
        "2",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-g",
        str(GOP),
        "-sc_threshold",
        "0",
        "-flags:v",
        "+cgop",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-f",
        "hls",
        "-hls_time",
        str(SECONDS),
        "-hls_playlist_type",
        "vod",
        "-hls_segment_type",
        "mpegts",
        "-hls_flags",
        "independent_segments",
        "-start_number",
        "0",
        "-hls_segment_filename",
        "part%02d.ts",
        PLAYLIST,
        folder=folder,
    )


def check_playlist(text: str) -> None:
    # Strict allowlist for this generator, not a general HLS parser.
    expected = [
        "#EXTM3U",
        "#EXT-X-VERSION:6",
        f"#EXT-X-TARGETDURATION:{SECONDS}",
        "#EXT-X-MEDIA-SEQUENCE:0",
        "#EXT-X-PLAYLIST-TYPE:VOD",
        "#EXT-X-INDEPENDENT-SEGMENTS",
    ]
    for name in SEGMENTS:
        expected.extend([f"#EXTINF:{SECONDS:.6f},", name])
    if text.splitlines() != expected + ["#EXT-X-ENDLIST"]:
        raise ValueError("Invalid VOD playlist, duration or segment sequence")


def checked(path: Path) -> Path:
    if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= LIMIT:
        raise ValueError(f"Missing or invalid file: {path.name}")
    return path


def validate(folder: Path) -> None:
    check_playlist(checked(folder / PLAYLIST).read_text(encoding="utf-8"))
    origin = None
    audio_end = None
    for i, name in enumerate(SEGMENTS):
        size = checked(folder / name).stat().st_size
        source = [
            "-protocol_whitelist",
            "file",
            "-f",
            "mpegts",
            "-threads",
            "2",
            "-i",
            name,
        ]
        raw = run(
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_name,duration,start_time,sample_rate:frame=media_type,key_frame,best_effort_timestamp_time,nb_samples",
            "-of",
            "json",
            *source,
            folder=folder,
        )
        data = json.loads(raw)
        video, audio = data["streams"]
        frames = [f for f in data["frames"] if f["media_type"] == "video"]
        samples = sum(
            f["nb_samples"] for f in data["frames"] if f["media_type"] == "audio"
        )
        keys = [j for j, f in enumerate(frames) if f["key_frame"]]
        if (
            video["codec_name"] != "h264"
            or audio["codec_name"] != "aac"
            or len(frames) != GOP
            or keys != [0]
            or audio["sample_rate"] != "48000"
            or abs(samples / 48000 - SECONDS) > 0.1
            or abs(float(video["duration"]) - SECONDS) > 0.001
        ):
            raise ValueError(f"Unexpected streams or GOP in {name}")
        start = float(frames[0]["best_effort_timestamp_time"])
        if origin is None:
            audio_end = start - 1024 / 48000
            origin = start
        audio_start = float(audio["start_time"])
        if audio_end is None or abs(audio_start - audio_end) > 0.001:
            raise ValueError(f"Audio discontinuity in {name}")
        audio_end = audio_start + samples / 48000
        for j, frame in enumerate(frames):
            pts = float(frame["best_effort_timestamp_time"])
            if abs(pts - origin - i * SECONDS - j / FPS) > 0.001:
                raise ValueError(f"Misaligned frame in {name}")
        run(
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-xerror",
            "-err_detect",
            "explode",
            *source,
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
            folder=folder,
        )
        print(
            name,
            size,
            "bytes",
            video["duration"],
            "s, keyframe PTS",
            start,
            "audio samples",
            samples,
            "decoded",
        )

    if (
        origin is None
        or audio_end is None
        or abs(audio_end - origin - len(SEGMENTS) * SECONDS) > 0.025
    ):
        raise ValueError("Audio does not span the presentation")


if __name__ == "__main__":
    try:
        with TemporaryDirectory(dir=ROOT, prefix="build-") as temp:
            folder = Path(temp)
            generate(folder)
            validate(folder)
            if OUTPUT.is_symlink():
                raise ValueError("Refusing symlink output")
            OUTPUT.mkdir(exist_ok=True)
            for filename in (*SEGMENTS, PLAYLIST):
                (folder / filename).replace(OUTPUT / filename)
    except (ValueError, OSError, KeyError) as error:
        raise SystemExit(str(error)) from error
