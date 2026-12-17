# P1.5 progressive MP4 delivery

Use [local PostgreSQL setup](LOCAL_DEVELOPMENT.md) with a configured
`STREAMX_DATABASE_URL` and Python 3.12, Node 24, uv, FFmpeg and FFprobe.
FFmpeg needs libx264, AAC, drawtext and a monospace font available through
its font configuration. Run all API commands from `apps/api`. Use a
disposable database and a private directory writable by the API operator.

## Linux

~~~sh
python3.12 --version
uv sync --locked --python "$(command -v python3.12)"
uv run --locked alembic upgrade head
uv run --locked alembic check
uv run --locked python -m app.db.seed
export STREAMX_MEDIA_ROOT="$PWD/local-media/private"
export STREAMX_DEMO_REMOTE=1
export STREAMX_COOKIE_SECURE=0
uv run --locked python -m app.media.demo generate ./local-media/demo-origin
~~~

In another terminal in `apps/api`, start the separate origin.

~~~sh
STREAMX_DEMO_WEB_ORIGIN=http://127.0.0.1:3000 uv run --locked python -m app.media.demo serve ./local-media/demo-origin
~~~

Back in the first terminal, register the assets and start FastAPI.

~~~sh
rights=(--rights-holder streamX --license synthetic-demo --origin streamx-ffmpeg --confirm-rights)
uv run --locked python -m app.media.register local_mp4 the-last-monsoon ./local-media/demo-origin/monsoon-demo.mp4 "${rights[@]}"
uv run --locked python -m app.media.register remote_mp4 signal-beyond ./local-media/demo-origin/signal-demo.mp4 "${rights[@]}"
uv run --locked python -m app.media.register local_mp4 the-ledger-room ./local-media/demo-origin/ledger-demo.mp4 --season 1 --episode 1 "${rights[@]}"
uv run --locked python -m app.media.register local_mp4 sunday-table ./local-media/demo-origin/sunday-demo.mp4 --season 1 --episode 1 "${rights[@]}"
uv run --locked python -m app
~~~

In another terminal from the repository root, start the web server.

~~~sh
cd apps/web
npm ci --ignore-scripts
npm run dev -- --hostname 127.0.0.1
~~~

## PowerShell

In `apps/api`, use a locally configured PostgreSQL URL in this terminal.
If no launcher is available, the fallback checks `python.exe` on PATH.

~~~powershell
$streamxPython = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
  $streamxPython = py -3.12 -c "import sys; print(sys.executable)" 2>$null
}
if (!$streamxPython -and (Get-Command python -ErrorAction SilentlyContinue)) {
  $streamxPython = python -c "import sys; print(sys.executable if sys.version_info[:2]==(3,12) else '')"
}
if (!$streamxPython) { throw "Install Python 3.12 and reopen PowerShell." }
uv sync --locked --python $streamxPython
uv run --locked alembic upgrade head
uv run --locked alembic check
uv run --locked python -m app.db.seed
$env:STREAMX_MEDIA_ROOT = Join-Path $PWD "local-media/private"
$env:STREAMX_DEMO_REMOTE = "1"
$env:STREAMX_COOKIE_SECURE = "0"
uv run --locked python -m app.media.demo generate ./local-media/demo-origin
~~~

In a second PowerShell terminal in `apps/api`, run the origin.

~~~powershell
$env:STREAMX_DEMO_WEB_ORIGIN = "http://127.0.0.1:3000"
uv run --locked python -m app.media.demo serve ./local-media/demo-origin
~~~

Return to the first terminal.

~~~powershell
$rights = @("--rights-holder","streamX","--license","synthetic-demo","--origin","streamx-ffmpeg","--confirm-rights")
uv run --locked python -m app.media.register local_mp4 the-last-monsoon ./local-media/demo-origin/monsoon-demo.mp4 @rights
uv run --locked python -m app.media.register remote_mp4 signal-beyond ./local-media/demo-origin/signal-demo.mp4 @rights
uv run --locked python -m app.media.register local_mp4 the-ledger-room ./local-media/demo-origin/ledger-demo.mp4 --season 1 --episode 1 @rights
uv run --locked python -m app.media.register local_mp4 sunday-table ./local-media/demo-origin/sunday-demo.mp4 --season 1 --episode 1 @rights
uv run --locked python -m app
~~~

In another terminal from the repository root, run the web server.

~~~powershell
Set-Location apps/web
npm.cmd ci --ignore-scripts
npm.cmd run dev -- --hostname 127.0.0.1
~~~

Open http://127.0.0.1:3000, register a disposable account, then browse
The Last Monsoon or Signal Beyond and start playback. For a different web
port set the matching API origin and demo web origin. Disable insecure cookies
only during loopback HTTP testing. Windows commands were documented on Linux.

## Delivery and controls

POST creates a random session bound to the authenticated login, playable and
selected source. Sessions expire within 20 minutes, capped by login and rights
expiration. GET describes the session and DELETE revokes it. The player polls
authorization every 15 seconds and stops at known expiration. Media GET and
HEAD check authentication, owner, login, provenance, publication and readiness.

The local object key is a content digest. Operators stage immutable objects
outside the web root and the database stores metadata and verified tracks.
Reads yield bounded 64 KiB chunks, closing files on completion or disconnect.
Full responses use 200, valid single ranges use 206 and malformed, multipart
or unsatisfiable ranges use 416. HEAD has corresponding headers without a
body. Protected media uses `Cache-Control: private, no-store`.

Probe and decode use argument arrays, timeouts and controlled MP4 validation.
The local lab caps object size at 128 MiB and decoding work at the first 120
seconds. A failed transaction can leave an unreferenced immutable blob.
Inspect references during maintenance before removing any object. Keep the
storage root administrator-owned. The remote specimen is inspected on the
origin side. The API uses one bounded prefix and size check of the fixed
origin without downloading the full file. This check does not replace the
operator's attestation that the origin serves the validated media.

## Measured loopback demonstration

All four assets were 20 seconds, 640×360, 24 fps, with H.264 video and AAC audio.

| Catalogue entry | Source | Origin bytes | Bytes in streamX storage |
|---|---|---:|---:|
| The Last Monsoon | Local | 1,899,514 | 1,899,514 |
| Signal Beyond | Remote | 1,911,675 | 0 |
| The Ledger Room S1E1 | Local | 1,916,947 | 1,916,947 |
| Sunday Table S1E1 | Local | 1,910,821 | 1,910,821 |

Chromium requested local `bytes=0-` and received 206 with
`Content-Range: bytes 0-1899513/1899514`. The independent origin served
`bytes=1048576-` with 206 and advertised 863,099 response bytes. A separate
32-byte request for bytes 12–43 read exactly 32 bytes. Response lengths
do not measure consumed, buffered or cached bytes.

One Chromium run measured 762.0 ms for local startup, 371.0 ms for remote
startup, 723.1 ms for mobile local startup and 44.8 ms for local seek recovery.
Startup measures the test action to observed playhead advance. The seek
measurement used already available media. The integration test counted three
SQL statements per protected local range request. Sample process RSS was
79,036 KiB for the API and 37,756 KiB for the origin. These observations
describe this tiny loopback lab and do not establish production throughput.

## Browser regression and evidence

With the populated lab running, use the API virtual environment, which
includes Playwright. Install a matching Chromium through the setup in
[local development](LOCAL_DEVELOPMENT.md) or provide Chromium on PATH.
The test creates disposable accounts, so use a development database.
Set `STREAMX_MEDIA_EVIDENCE` to an absolute directory outside Git to
capture screenshots, a silent 50-second screen recording, and redacted
range headers and timings. Leave it unset for assertions alone.

From the repository root on Linux:

~~~sh
apps/api/.venv/bin/python apps/web/tests/playback_browser.py
~~~

From the repository root in PowerShell:

~~~powershell
& .\apps\api\.venv\Scripts\python.exe .\apps\web\tests\playback_browser.py
~~~

The browser test uses default ports 3000 for Next.js and 8100 for FastAPI.
Override them with `STREAMX_WEB_URL` and `STREAMX_PLAYBACK_API`. The origin
remains on 8175. The test checks real playback, both network paths, account
isolation and revocation. It advances the browser clock to exercise the
player's expiration timer. The PostgreSQL integration test independently
checks server expiration of a session.

## P1.6 single-rendition HLS

Follow the P1.5 setup above through MP4 registration. Keep the source UUID
printed by each registration command. The HLS command packages an existing
authorized MP4 and inherits its provenance. A local derivative shares the
parent's owned asset and stores a package beside the private MP4. The Signal
Beyond derivative stays at the independent origin. The origin can be started
before packaging and serves the HLS objects as soon as registration succeeds.

On Linux, in `apps/api` with the same database and private media root:

~~~sh
uv run --locked python -m app.media.hls_register "$LOCAL_MP4_SOURCE"
uv run --locked python -m app.media.hls_register "$REMOTE_MP4_SOURCE" --origin-folder ./local-media/demo-origin
~~~

On Windows PowerShell, with the source UUIDs assigned in the terminal:

~~~powershell
uv run --locked python -m app.media.hls_register $localMp4Source
uv run --locked python -m app.media.hls_register $remoteMp4Source --origin-folder ./local-media/demo-origin
~~~

Use the local command for movie and episode sources. HLS priority defaults to 5
and the P1.5 MP4 priority defaults to 10. Retain an MP4-first title for comparison
by passing `--priority 15` when first registering its HLS derivative. Identical
registration verifies the package again and returns the existing source ID.
Run `npm ci --ignore-scripts` to install the locked web dependencies, then
start the web and API servers as above. Open a packaged title and select Play.
Native HLS is preferred when advertised by the browser. Other compatible
browsers use the pinned HLS.js 1.6.13, licensed under Apache-2.0.

FFmpeg encodes 24 fps H.264 with closed two-second GOPs and one AAC stream,
then writes a VOD media playlist with independently decodable MPEG-TS
segments. Registration checks file names and counts, total duration, segment
frame counts and starting keyframes, and decodes both tracks in each segment
before publishing. The operator-owned package directory must remain immutable
while registered. The profile has no variant ladder or subtitle rendition.

Every local request resolves a manifest or listed segment against the
source bound to the owning login. Both playlist and segments use no-store.
Revoking the parent MP4 registration also denies further requests to its
HLS derivative. A CSRF-protected renewal extends the same session ID by up to
20 minutes at a time, bounded by login, existing idle policy, and rights
expiry. Expired or revoked playback sessions require a new authorized start.
Renewal does not change the authentication session or extend its idle window.
Media already buffered, an in-flight response, and independently reachable
remote URLs are outside request-time revocation.

Install Chromium and Playwright as described above. From the repository root
run `apps/api/.venv/bin/python apps/web/tests/hls_browser.py`. In PowerShell
use `& .\apps\api\.venv\Scripts\python.exe .\apps\web\tests\hls_browser.py`.
The browser workflow expects local HLS for The Last Monsoon and The Ledger
Room S1E1, remote HLS for Signal Beyond, and MP4-first playback for Sunday Table
S1E1. Optional `STREAMX_HLS_EVIDENCE` writes screenshots and redacted HTTP
observations outside the repository. For affected backend tests, stop the demo
origin so port 8175 is free and run `uv run --locked pytest -q
tests/test_hls_playback.py tests/test_playback.py tests/test_catalogue.py
tests/test_identity.py` in `apps/api` with a disposable test database.
