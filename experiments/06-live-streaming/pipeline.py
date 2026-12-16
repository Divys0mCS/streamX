"""A single synthetic RTMP source and a stream-copy HLS receiver."""

import re


def commands(
    port: int, width: int = 640, height: int = 360, fps: int = 24
) -> tuple[list[str], list[str]]:
    if any(type(i) is not int for i in (port, width, height, fps)) or not (
        1024 <= port <= 65535
        and 320 <= width <= 1280
        and 180 <= height <= 720
        and width % 2 == height % 2 == 0
        and 12 <= fps <= 30
    ):
        raise ValueError("Invalid profile")
    url = f"rtmp://127.0.0.1:{port}/live/pattern"
    base = ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-nostats"]
    receiver = base + [
        "-listen",
        "1",
        "-timeout",
        "10",
        "-f",
        "flv",
        "-analyzeduration",
        "500000",
        "-probesize",
        "512000",
        "-i",
        url,
        "-map",
        "0:v",
        "-map",
        "0:a",
        "-c",
        "copy",
        "-f",
        "hls",
        "-hls_time",
        "2",
        "-hls_list_size",
        "6",
        "-hls_delete_threshold",
        "3",
        "-hls_flags",
        "delete_segments+independent_segments+temp_file+omit_endlist",
        "-hls_segment_filename",
        "part%d.ts",
        "live.m3u8",
    ]
    publisher = base + [
        "-re",
        "-readrate_initial_burst",
        "0",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={width}x{height}:rate={fps}",
        "-re",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:sample_rate=48000",
        "-vf",
        r"drawtext=font=monospace:text='%{pts\:hms}   UTC %{gmtime\:%H-%M-%S}':fontsize=18:fontcolor=white:box=1:boxcolor=black@0.85:boxborderw=8:x=(w-tw)/2:y=h/2",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-threads",
        "2",
        "-tune",
        "zerolatency",
        "-g",
        str(2 * fps),
        "-sc_threshold",
        "0",
        "-flags:v",
        "+cgop",
        "-pix_fmt",
        "yuv420p",
        "-b:v",
        "900k",
        "-maxrate",
        "1200k",
        "-bufsize",
        "1800k",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-stats_enc_pre:v",
        "pipe:2",
        "-stats_enc_pre_fmt:v",
        "input {n}",
        "-stats_enc_post:v",
        "pipe:2",
        "-stats_enc_post_fmt:v",
        "output {n}",
        "-f",
        "flv",
        url,
    ]
    return receiver, publisher


def parse(text: str) -> tuple[int, list[str]]:
    lines = text.splitlines()
    if (
        lines[:3] != ["#EXTM3U", "#EXT-X-VERSION:6", "#EXT-X-TARGETDURATION:2"]
        or not 7 <= len(lines) <= 17
        or len(lines) % 2 != 1
        or lines[4] != "#EXT-X-INDEPENDENT-SEGMENTS"
    ):
        raise ValueError("Invalid live header")
    m = re.fullmatch(r"#EXT-X-MEDIA-SEQUENCE:(\d+)", lines[3])
    if not m:
        raise ValueError("Invalid sequence")
    seq = int(m[1])
    names = lines[6::2]
    for i, name in enumerate(names):
        if name != f"part{seq + i}.ts" or lines[5 + 2 * i] != "#EXTINF:2.000000,":
            raise ValueError("Unexpected timeline")
    return seq, names
