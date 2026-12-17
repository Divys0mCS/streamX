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
