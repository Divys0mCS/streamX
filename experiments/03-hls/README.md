# P0.3 · One HLS rendition on localhost

This eight-second video on demand (VOD) example uses 640×360 moving test
patterns at 24 fps and a 440 Hz tone. Start with the volume low.
No source download, account or running P0.1/P0.2 service is needed.

## Reproduce from the repository root

Use trusted installations of Python 3.12, FFmpeg and FFprobe 7.1.5 with
lavfi, libx264, AAC and the HLS muxer. Python's standard library handles
packaging orchestration, validation, HTTP and unit tests. The browser suite
also needs Playwright for Python 1.62.0 and Chromium with H.264/AAC support
(on PATH as chromium or installed for Playwright). Tested with Chromium 156.
The optional local fallback uses Node 24/npm 11 for installation only.

The npm command downloads **only hls.js 1.6.13** from registry.npmjs.org
using the lockfile integrity hash and no lifecycle scripts. Use an approved
network or add --offline if already cached. The dependency is Apache-2.0,
see node_modules/hls.js/LICENSE. The page uses no CDN. Native HLS needs
no npm installation. Install the fallback for the full browser suite.

### Linux
```sh
cd experiments/03-hls
npm ci --ignore-scripts --no-audit --no-fund --registry=https://registry.npmjs.org
python3 pack.py
python3 -m unittest -v
python3 check_hls_browser.py
python3 serve.py
```

### Windows PowerShell
```powershell
Set-Location experiments/03-hls
npm.cmd ci --ignore-scripts --no-audit --no-fund --registry=https://registry.npmjs.org
py -3.12 pack.py
py -3.12 -m unittest -v
py -3.12 check_hls_browser.py
py -3.12 serve.py
```

Open `http://127.0.0.1:8030/` on the server machine. Stop with Ctrl+C.
If port 8030 is occupied, stop your earlier copy. The automated tests use
ephemeral loopback ports. If packaging fails, check `ffmpeg -encoders` and
`ffmpeg -muxers`. Stop serving before regenerating. The runner validates in
a temporary directory then replaces the four reserved output files and
finally the playlist. This is a local workflow, without atomic set replacement.

## Follow one request

1. The HTML video control prefers native HLS. Otherwise local HLS.js reads
   the playlist and remuxes TS into media fragments for Media Source Extensions.
2. GET /index.m3u8 returns application/vnd.apple.mpegurl. EXTM3U heads
   the text file. Version 6 supports the independent-segments declaration.
   Target duration is two seconds. Media sequence zero numbers the first
   segment. Each EXTINF in seconds applies to the relative URI on the next
   line. VOD and ENDLIST describe a complete, fixed presentation.
3. GET /part00.ts and later requests return video/mp2t. MPEG transport
   stream packets carry timestamped H.264 and AAC together. At 24 fps,
   -g 48 sets a two-second GOP limit. -sc_threshold 0 disables extra scene
   cuts and -flags:v +cgop closes GOPs. The HLS muxer cuts on keyframes
   with -hls_time 2. The independent_segments flag advertises that property.
4. Verify the claim by starting a fresh decoder on each segment. FFprobe
   checks that only frame zero is a keyframe, that every frame lands on
   the expected timeline, and that both tracks are present. FFmpeg decodes
   both to a null sink with errors treated as failures. AAC packets contain
   1,024 samples. They do not divide two seconds evenly at 48 kHz. The
   validator accounts for encoder priming, checks successive audio start
   times against decoded sample counts and checks final coverage.
5. In DevTools Network filter for m3u8 and ts, reload, play, pause, change
   volume and seek forward and backward. Compare the Network panel with
   the page's Resource Timing entries, buffered time ranges and events.
   Some native implementations omit media requests from Resource Timing.
   A seek into buffered media may generate no new HTTP traffic.

P0.1 used Range requests and a single MP4 index. Here the playlist maps
time to separate objects. A two-second boundary allows a decoder to start
at that segment. The player may prefetch the whole short presentation.

## Scope and failure behavior

Only the documented fixed playlist profile is accepted, including exact
tag order, duration formatting and filenames. A different valid HLS dialect
can fail this lab's validator. Invalid playlist content returns 422. Missing
files and unknown routes return 404. A failed presentation shows an alert
and reload button. Regenerate damaged assets before reloading.

Inputs are synthetic lavfi sources. FFmpeg uses argument arrays, no stdin,
a 60-second timeout per call and two video encoder threads. Validation reads
local TS files only. The server maps fixed names, rejects symlinks, checks
a 4 MiB per-file limit and uses a five-second socket timeout. No public
access, authentication, load controls, adaptive switching or live window.
Generated media, temporary builds and node_modules are ignored locally.
See [observations](../../docs/PROGRESS.md) and [ADR-014](../../docs/DECISIONS.md).
