# streamX 06 · Local live streaming

Run a single synthetic channel on a trusted computer. No external stream,
credentials, OBS, CDN or separate media server is required.

## Prerequisites

Use CPython 3.12 (tested 3.12.14), Node 24/npm 11, FFmpeg and FFprobe
7.1.5 on PATH. FFmpeg needs native RTMP input/output with listen, FLV,
HLS, MPEG-TS, lavfi, drawtext with a monospace font, libx264, AAC,
stats_enc_pre/post and readrate_initial_burst. Use a full FFmpeg build.
Chromium on PATH as chromium or a matching locally installed Playwright
Chromium is needed only for automated browser tests.

The install commands below contact PyPI and npm on your computer. Review
the pinned files first. For a prepared offline environment use
`--no-index --find-links WHEEL_DIRECTORY` with pip and
`--offline --cache CACHE_DIRECTORY` with npm ci. No runtime CDN scripts.

### Windows PowerShell from repository root

First detect the runtime. The launcher may be missing even if python.exe
is installed. If neither finds 3.12, install CPython 3.12 from python.org
with the launcher, reopen PowerShell and repeat this block.

~~~powershell
Set-Location experiments\06-live-streaming
Get-Command py,python,ffmpeg,ffprobe,node,npm.cmd -ErrorAction SilentlyContinue
$exe = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
  py -0p
  $exe = py -3.12 -c "import sys; print(sys.executable)" 2>$null
}
if (!$exe -and (Get-Command python -ErrorAction SilentlyContinue)) {
  $exe = python -c "import sys; print(sys.executable if sys.version_info[:2]==(3,12) else '')"
}
if (!$exe) { throw "Install Python 3.12 first, then rerun detection." }
& $exe --version
& $exe -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
npm.cmd ci --ignore-scripts --no-audit --no-fund
ffmpeg -hide_banner -protocols | Select-String rtmp
ffmpeg -hide_banner -filters | Select-String drawtext
ffprobe -version
& $python live_app.py
~~~

Leave that window running. Open http://127.0.0.1:8060/ in Edge or Chrome.
Click Start, wait for the timecode, then open the same address in another
window. Try Go Live and Restart. Stop ends the broadcast for everyone.
Ctrl+C shuts down the server. No PowerShell activation policy change needed.

Optional automated checks in a second PowerShell at repository root with
the first server idle. Use an approved Playwright Chromium installation.
The browser check deliberately kills its own test publisher.

~~~powershell
Set-Location experiments\06-live-streaming
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r browser.txt
& $python -m unittest -v
& $python check_live_browser.py
& $python endurance_test.py
& $python report.py
~~~

### Linux from repository root

~~~sh
cd experiments/06-live-streaming
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r browser.txt
npm ci --ignore-scripts --no-audit --no-fund
ffmpeg -hide_banner -protocols | grep rtmp
ffmpeg -hide_banner -filters | grep drawtext
ffprobe -version
python live_app.py
~~~

Use the same URL and controls. In a second terminal in this directory
activate the venv and run the following with the first server idle.

~~~sh
python -m unittest -v
node --check live.js
python check_live_browser.py
python endurance_test.py
python report.py
~~~

Tests use ephemeral ports except endurance_test.py, which operates the
idle application on 8060 for five minutes and stops the stream.
check_live_browser.py records 41 seconds of sampled frames from two
actual pages. Its opening caption marks the late viewer. It also captures
PNG screenshots, browser.json, socket endpoints and M3U8 snapshots.
report.py combines that run with endurance.json into evidence/measurements.md.
The evidence directory is ignored. Regenerating replaces its results.

## How the pipeline works

1. Start creates an isolated temporary working directory and a random session
   URL. The listener starts first. psutil verifies its loopback TCP listen
   address before the publisher starts. One FFmpeg process accepts one RTMP
   connection and remuxes the FLV stream. Another generates testsrc2 and
   sine audio in real time with -re, elapsed PTS and a UTC clock. For a
   different profile launch `python live_app.py --width 800 --height 450 --fps 25`.
   Use even dimensions from 320×180 to 1280×720 and integer 12–30 fps.
2. x264 veryfast, zerolatency and two threads keep encoding practical.
   The encoder targets 900 kb/s with 1200 kb/s maxrate and 1800 kb buffer.
   Closed GOPs and disabled scene cuts place a keyframe every two seconds.
   AAC targets 96 kb/s. RTMP pushes a continuous stream over TCP. The
   receiver uses -c copy to avoid another lossy encoding pass.
3. Each viewer independently pulls ordinary HLS over HTTP. A VOD playlist
   describes a fixed presentation with ENDLIST. Here FFmpeg writes complete
   TS objects and updates the live playlist by temporary-file rename.
   The first listed segment number advances as the six-slot window rolls.
   Three more segments normally remain for roughly six seconds of grace.
   The watchdog stops the feed on excess files, worker exit, invalid playlist
   or ten seconds without progress. A 24-line log and 16-update history
   bound diagnostics. Stop requests FFmpeg quit, kills a stuck child after
   a timeout, reaps both and removes the session. Use normal shutdown.
   Forced OS termination of the Python process cannot guarantee cleanup.
4. Stop or failure withdraws the feed. No final VOD or ENDLIST is produced.
   The current unavailable stream returns 503, expired objects and old
   sessions 410, unknown files 404. Restart starts sequence zero under a
   fresh path. This timeline break needs no in-playlist discontinuity tag.
   Browsers poll diagnostics every 500 ms, discard the old player and attach
   the new one. Restart is an explicit operator action. A stalled player
   retries locally after 12 s. Pausing one player leaves the source running.
5. HLS.js is the default for consistent telemetry. Try /?native for native
   HLS with a three-segment startup window. A native error can fall back to
   HLS.js. Native engines may hide network timings and seekable bounds.
   When those bounds are absent the dashboard leaves the edge blank and
   Go Live reloads the stream. Otherwise Go Live seeks three seconds behind
   the latest player-known edge to keep some buffer.

## Timing and interpretation

The live edge is the end of the most recently loaded HLS.js playlist on
the player timeline, or the native seekable end. Subtract currentTime for
the gap. It fluctuates as segments arrive. The server history may already
be ahead. requestVideoFrameCallback supplies a frame mediaTime and predicted
display time. Match its fragment number to the corresponding GOP's first
pre-encoder timestamp and add the frame offset within that fragment.
Subtract that estimate from the predicted display epoch. This uses one
machine clock, regular frame spacing and FFmpeg pipe receipt times.
Scheduling, mux timestamp rounding and compositor timing introduce error.
It cannot establish physical glass-to-glass latency.

The pre/post encoder pipe interval samples the latest completed frame per
observed update. Segment mtime minus first source frame includes accumulation,
encoding, transport and remuxing. Playlist minus segment mtime approximates
publication. Filesystem timestamps precede some rename and HTTP work.
Attach to playing includes fetch, buffering and decode. These overlapping
intervals cannot be added to derive a total. The five-minute run samples
top-level file lengths, worker CPU and RSS roughly once per second. Shared
pages can be counted twice and transient files missed. Other tests can
compete for CPU. This is a local learning exercise.

A WebSocket echo traverses a control path without encoding frames, waiting
for segment boundaries or filling a decoder buffer. Phase 4 adds broadcaster
authorization, protected playback, channel metadata and operational recovery.
LL-HLS would also need partial segments, coordinated playlist reloads and
compatible origin, cache and player behavior. Short ordinary HLS segments
alone do not provide those capabilities.

## Safety and licenses

Keep loopback private. Same-origin POSTs with X-Live and fixed action names,
host validation, no CORS, CSP, bounded file reads and path allowlists limit
browser access. Any trusted local process can still access the experiment.
There is no authentication, TLS or hostile-publisher isolation. Never expose
these ports. Missing media after a restart requires the new session URL.
Inspect FFmpeg diagnostics for missing fonts, codec support or port failures.
FastAPI, Pydantic, pydantic-core, annotated-types, annotated-doc, typing-inspection,
AnyIO, h11 and pyee use MIT. Uvicorn, Starlette, websockets, idna, Click and
Windows-only Colorama use BSD-3-Clause. typing-extensions uses PSF-2.0.
Playwright and hls.js 1.6.13 use Apache-2.0. greenlet uses MIT and PSF-2.0.
Chromium and FFmpeg are external tools with their own licenses and notices.
The libx264-enabled FFmpeg build uses GPL components.
psutil 7.2.2 uses BSD-3-Clause.
