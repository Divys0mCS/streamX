"""Generate, measure and verify each file sequentially."""

import json
import platform
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any

from media import MediaError, generate, run, transcode, validate

ROOT = Path(__file__).resolve().parent
CASES = [
    (1080, 23, None),
    (720, 23, None),
    (480, 23, None),
    (720, 18, None),
    (720, 30, None),
    (720, None, 800),
    (720, None, 2400),
]


def measure(folder: Path) -> list[dict[str, Any]]:
    rows = []
    source = folder / "source.mp4"
    start = perf_counter()
    generate(source)
    elapsed = perf_counter() - start
    original = validate(source, 1080)
    rows.append(dict(name="source", seconds=round(elapsed, 3), ratio=1.0, **original))
    for height, crf, kbps in CASES:
        mode = f"crf{crf}" if crf is not None else f"{kbps}k"
        name = f"{height}p-{mode}"
        output = folder / f"{name}.mp4"
        start = perf_counter()
        transcode(source, output, height, crf=crf, kbps=kbps)
        elapsed = perf_counter() - start
        info = validate(output, height)
        rows.append(
            dict(
                name=name,
                seconds=round(elapsed, 3),
                ratio=round(original["bytes"] / info["bytes"], 2),
                **info,
            )
        )
    return rows


def main() -> None:
    versions = [
        run([tool, "-version"]).splitlines()[0] for tool in ("ffmpeg", "ffprobe")
    ]
    with TemporaryDirectory(dir=ROOT, prefix="run-") as temp:
        folder = Path(temp)
        rows = measure(folder)
        system = f"{platform.system()} {platform.machine()}, Python {platform.python_version()}"
        report = dict(system=system, tools=versions, decode="all passed", files=rows)
        lines = [
            "# Synthetic MP4 comparison",
            "",
            system,
            "",
            *versions,
            "",
            "All files passed full audio and video decoding. Rates use decimal kb/s.",
            "Time covers generation or transcoding only. Ratio = source bytes / file bytes.",
            "",
            "| File | Pixels | Bytes | Video kb/s | Total kb/s | Wall s | Ratio |",
            "|---|---|---:|---:|---:|---:|---:|",
        ]
        for r in rows:
            lines.append(
                f"| {r['name']} | {r['width']}×{r['height']} | {r['bytes']} | "
                f"{r['video_bps'] / 1000:.1f} | {r['total_bps'] / 1000:.1f} | "
                f"{r['seconds']} | {r['ratio']} |"
            )
        lines += [
            "",
            "## Stream checks",
            "",
            "| File | Video / audio | Duration s | FPS | Frames | Keyframes (s) | GOP frames |",
            "|---|---|---:|---:|---:|---|---|",
        ]
        for r in rows:
            lines.append(
                f"| {r['name']} | {r['video']} / {r['audio']} | {r['duration']} | "
                f"{r['fps']} | {r['frames']} | {r['key_seconds']} | {r['gop_frames']} |"
            )
        for path in folder.glob("*.mp4"):
            path.replace(ROOT / path.name)
        (ROOT / "comparison.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
        (ROOT / "comparison.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\n".join(lines))


if __name__ == "__main__":
    try:
        main()
    except (MediaError, OSError) as exc:
        raise SystemExit(str(exc)) from exc
