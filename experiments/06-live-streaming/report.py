"""Summarize the two runs without mixing their timelines."""

import json
from pathlib import Path
from statistics import median

folder = Path("evidence")
b = json.loads((folder / "browser.json").read_text())
e = json.loads((folder / "endurance.json").read_text())
samples = b["samples"]
rows = e["rows"]
segments = list(
    {r["latest"]["total"]: r["latest"] for r in rows if r["latest"]}.values()
)
lines = [
    "# streamX · Local RTMP to live HLS",
    "",
    "Linux Chromium, two separate tests. Times include scheduling effects.",
    "",
    "| Measurement | N | Min | Median | Max | Range |",
    "|---|---:|---:|---:|---:|---:|",
]


def summarize(label: str, values: list[float]) -> None:
    lines.append(
        f"| {label} | {len(values)} | {min(values):.3f} | {median(values):.3f} | {max(values):.3f} | {max(values) - min(values):.3f} |"
    )


lags = []
for sample in samples:
    f = sample["frame"]
    origin = next(
        x["source"] for x in sample["diagnostics"] if x["total"] == f["sn"] + 1
    )
    lags.append(f["epoch"] - origin - (f["media"] - f["start"]))
summarize("Viewer A behind edge (s)", [r["gap"] for r in samples])
summarize("Source to predicted presentation (s)", lags)
summarize("Encoder pipe interval (ms)", [s["encode_ms"] for s in segments])
summarize(
    "Accumulation + transport + packaging (s)",
    [s["completed"] - s["source"] for s in segments],
)
summarize(
    "Playlist minus segment mtime (ms)",
    [1000 * (s["published"] - s["completed"]) for s in segments],
)
summarize(
    "Sustained edge gap after 10 s (s)", [r["gap"] for r in rows if r["time"] > 10]
)
summarize("Two workers CPU (% of one core)", [r["cpu"] for r in rows])
summarize("Summed worker RSS (MiB)", [r["rss"] / 2**20 for r in rows])
summarize("Storage after 30 s (bytes)", [r["bytes"] for r in rows if r["time"] > 30])
last = rows[-1]
lines += [
    "",
    f"Attachment to first playing event {samples[0]['playingAt'] - samples[0]['attached']:.1f} ms. Includes requests, buffering and decode.",
    f"Controlled delay, A moved from {b['delay'][0]:.2f} to {b['delay'][1]:.2f} s while B reached {b['delay'][2]:.2f} s. Go Live left {b['go']:.2f} s behind the edge.",
    "",
]
for v in "AB":
    paths = [
        x["path"] for x in b["requests"] if x["viewer"] == v and x["status"] == 200
    ]
    n = paths.count("live.m3u8")
    lines.append(
        f"- {v} received {n} playlists and {len(paths) - n} segments including repeats."
    )
lines += [
    "",
    f"At {last['time']} s, {last['latest']['total']} complete segments, sequence 0 → {last['latest']['sequence']}, {last['retained']} retained, peak {max(r['bytes'] for r in rows)} bytes, final {last['bytes']} bytes. Player retries {last['retries']}.",
    "",
    f"Browser events (performance clock in ms) {e['events']}",
    "",
    "Source time uses FFmpeg pre-encode pipe receipt for each GOP plus the presented frame’s offset from the HLS.js fragment start. Presentation uses requestVideoFrameCallback expectedDisplayTime and the browser epoch. Pipe buffering, clock alignment, frame cadence and timestamp rounding limit precision. No physical display measurement. Encoder values sample one recent frame per observed segment. File mtimes approximate publication and cannot isolate rename or HTTP delay. Storage samples cover top-level file lengths at roughly one-second intervals. RSS can double-count shared pages. Other local tests ran concurrently.",
    "",
    "## Captured playlists",
]
for playlist in b["playlists"]:
    lines += ["", "~~~m3u8", playlist.strip(), "~~~"]
(folder / "measurements.md").write_text("\n".join(lines) + "\n")
