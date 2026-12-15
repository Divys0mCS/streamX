# Development progress

Original handoff (historical): architecture planned, no implementation verified. Eraser reference exists; all application code, tests, infrastructure and deployment remain to be implemented. Do not claim previous code or tests exist. If repository inspection finds existing work, reconcile this status with evidence.

| Phase | Status |
|---|---|
| Architecture/specification | Initial draft prepared |
| P0 | P0.1 and P0.2 merged, P0.3 provisionally approved |
| P1 | Planned, not authorized |
| P2 | Planned, not authorized |
| P3 | Planned, not authorized |
| P4 | Planned, not authorized |
| P5 | Planned, not authorized |
| P6 | Planned, not authorized |

## 2026-12-15 · P0.1 complete (cloud machine date)

Started from the specification at 21d11d9 on a local phase-0.1 branch.
See [lab instructions](../experiments/01-http-video/README.md) for exact
generation, startup, HTTP examples and manual checks. No architecture change.
This exercises the media plane under ADR-002 and ADR-004.

From experiments/01-http-video on Linux, Python 3.12.14 and FFmpeg 7.1.5
generated the 289,537-byte synthetic MP4 using the documented POSIX command.
The output size may vary by encoder build.

- `python3 -m unittest -v` passed 7 tests, zero failures or skips. Full GET
  matched the file. HEAD reported 289537 with no body. Six single ranges
  returned 206 with exact slices, including bytes 8-31/289537 (24 bytes).
  Seven invalid or unsupported cases returned 416 with bytes */289537.
  Page, missing media and invalid paths behaved as expected.
- `python3 server.py` and, separately, `python3 check_browser.py` passed
  with Playwright 1.62.0 and Chromium 156.0.8078.79. Page GET returned 200.
  Chromium requested bytes=0- and bytes=262144- and received 206 headers
  for bytes 0-289536/289537 and bytes 262144-289536/289537 respectively.
  Both appeared before pause. Playback paused at 0.3123 s in one run,
  sought to 7 s then 2 s and resumed without further requests.
  Headers alone do not establish how many bytes arrived before first frame.
- `python3 -m compileall -q .` and `/tmp/streamx-tools/bin/ruff check .` passed.
  Strict mypy initially flagged an indirect test import. After importing
  ThreadingHTTPServer directly, all three files passed
  `PYTHONPATH=/tmp/streamx-tools python3 -m mypy --strict .`.
  Temporary tools installed with
  `python3 -m pip install --no-cache-dir --target /tmp/streamx-tools ruff==0.11.12 mypy==1.16.0`.

No known blocking application defects. Cloud checks used headless Linux only.
Windows, manual keyboard controls and throttled first-frame timing remain unverified.
Rollback by stopping the process, removing the generated lab fixture and
reverting only the P0.1 file changes. No migrations or deployed resources.
At P0.1 handoff the proposed next step was P0.2,
pending explicit authorization.

## 2026-12-15 · P0.2 complete (cloud machine date)

Based on P0.1 commit 2aad732. See the [lab](../experiments/02-ffmpeg/README.md),
[measurements](../experiments/02-ffmpeg/comparison.md) and ADR-013.
Linux x86_64, four CPU quota equivalents, Python 3.12.14, FFmpeg and FFprobe
7.1.5 with libx264 and AAC. From experiments/02-ffmpeg:

- `python3 lab.py` generated one 1080p source and seven H.264/AAC MP4 variants.
  All eight passed FFprobe metadata checks and full audio/video decoding.
  Each had 144 frames at 24 fps over six seconds and three 48-frame GOPs.
  At 720p, CRF 18 used 2,152,091 bytes and CRF 30 used 448,106 bytes.
  These are size observations only. No visual quality metric was measured.
- `python3 -m unittest -v` passed 9 tests including fresh decode checks.
  `/tmp/streamx-tools/bin/ruff check .` and
  `PYTHONPATH=/tmp/streamx-tools python3 -m mypy --strict .` passed.
- From experiments/01-http-video, `python3 -m unittest -v` passed 7 tests.
  With the local server running, `python3 check_browser.py` verified
  playback, pause, two seeks and resume. P0.1 files remain unchanged.

Windows commands are documented but untested. No observed application blocker.
To roll back, remove only the P0.2 lab outputs and revert its code and documentation
changes. P0.3 was the proposed next step at this checkpoint.

Checkpoint after PR #1 merged at 861968a: a fresh run in a temporary directory
matched every non-timing JSON field. Both Markdown tables matched the original
JSON, including its original elapsed times. All 16 tests passed again.
The existing listener on port 8000 returned an empty response, so the browser
check used a fresh P0.1 server on loopback port 40625 with only the test URL
adjusted in memory. Playback, pause, both seeks and resume passed.

## 2026-12-15 · P0.3 complete (cloud machine date)

Local phase-0.3 started at ac9e7ba and fast-forwarded to a00ebee. See [instructions](../experiments/03-hls/README.md)
and ADR-014. Linux, Python 3.12.14, FFmpeg/FFprobe 7.1.5, Playwright 1.62.0,
Chromium 156. In experiments/03-hls:

- Installed the approved hls.js 1.6.13 from registry.npmjs.org using
  `npm install --cache /tmp/streamx-npm --ignore-scripts --no-audit --no-fund --registry=https://registry.npmjs.org --fetch-retries=1`.
  The default npm cache was unavailable. Verified the lock with
  `npm ci --offline --cache /tmp/streamx-npm --ignore-scripts --no-audit --no-fund`.
- `python3 pack.py` twice produced four independent two-second H.264/AAC
  segments. In sequence 0–3, sizes were 196836, 209996, 198716 and 209244
  bytes. First-frame keyframe PTS values were 1.483333, 3.483333, 5.483333
  and 7.483333 seconds. Each had 48 video frames. Both tracks decoded.
- `python3 -m unittest -v` passed 6 P0.3, 9 P0.2 and 7 P0.1 tests when
  run in each lab directory. P0.1 Chromium regression passed with the same
  browser script pointed in memory at a fresh loopback server on port 37511.
- `python3 serve.py` served the lab on loopback port 8030.
  `python3 check_hls_browser.py` used a separate ephemeral server. Both
  native and local HLS.js playback passed duration, pause, volume, seeks to
  6.25 and 1 seconds, resume and end. The fallback test overrides only the
  browser's native HLS capability answer. Each path fetched index.m3u8 and
  all four TS files with 200. Native requested part00.ts twice. Native
  error tests showed alerts on malformed manifest (422) and missing first
  segment (404). Tests used isolated route overrides. No real assets changed.
- `node --check player.js`, Ruff lint/format, strict mypy and compileall
  passed. Windows and Safari remain untested. No known blocking defect.

Rollback by stopping the server and reverting just this lab and its docs.
P0.4 WebSocket fundamentals requires separate approval.

Final checkpoint: all 22 Python tests, P0.1 Chromium playback on an ephemeral
loopback port, both HLS playback paths and the native failure checks passed
again. A clean offline npm ci in a temporary directory reproduced the served
HLS.js bundle byte for byte. Verified Apache-2.0 in the installed license.
`npm audit --registry=https://registry.npmjs.org --cache /tmp/streamx-npm --ignore-scripts --json`
reported zero known vulnerabilities for this npm dependency tree. This check
does not cover system tools, Python packages or unpublished vulnerabilities.
