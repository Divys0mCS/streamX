# Run the six streamX experiments locally

Use CPython 3.12, FFmpeg and FFprobe 7.1.5, and Node 24 with npm 11.
FFmpeg needs lavfi, libx264 and AAC for the media labs. P0.5 and P0.6
also need drawtext and a monospace font. P0.6 needs RTMP listen support
and FFmpeg encoder statistics options. Use a loopback browser on the
same computer as the server. Linux was validated. Windows commands
are provided for reproduction.

## Windows PowerShell

From the repository root, enter the desired experiment directory.
Detect Python before creating an environment. The Windows launcher
can lack a 3.12 entry even when python.exe is available.

~~~powershell
Get-Command py,python,ffmpeg,ffprobe,node,npm.cmd -ErrorAction SilentlyContinue
$streamxPython = $null
if (Get-Command py -ErrorAction SilentlyContinue) {
  py -0p
  $streamxPython = py -3.12 -c "import sys; print(sys.executable)" 2>$null
}
if (!$streamxPython -and (Get-Command python -ErrorAction SilentlyContinue)) {
  $streamxPython = python -c "import sys; print(sys.executable if sys.version_info[:2]==(3,12) else '')"
}
if (!$streamxPython) { throw "Install Python 3.12, reopen PowerShell and repeat detection." }
& $streamxPython -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python --version
ffmpeg -version
ffprobe -version
node --version
npm.cmd --version
~~~

Replace each `python` below with `& $python` and `npm` with `npm.cmd`.
Direct invocation avoids needing PowerShell activation scripts.

## Linux

From the desired experiment directory:

~~~sh
python3.12 -m venv .venv
. .venv/bin/activate
python --version
ffmpeg -version
ffprobe -version
node --version
npm --version
~~~

## Dependencies

P0.1–P0.3 Python servers and Python tests use the standard library.
P0.4–P0.6 use `python -m pip install -r requirements.txt`.
For their browser checks install `browser.txt` instead. For P0.1 and P0.3
browser checks use the same Playwright pin as P0.6 from
`../06-live-streaming/browser.txt` or reuse a prepared test environment.
Use Chromium on PATH or a compatible installed Playwright Chromium.
If obtaining Playwright's browser is approved, run
`python -m playwright install chromium`. Installation commands use
package or browser download services. For offline reproduction use
`--no-index --find-links WHEEL_DIRECTORY` and a preinstalled browser.

In P0.3, P0.5 and P0.6 install HLS.js with
`npm ci --ignore-scripts --no-audit --no-fund`. Add
`--offline --cache CACHE_DIRECTORY` for a populated cache.

## Launch and verify

Run commands from the listed directory under `experiments/`.

| Lab | Prepare and launch | Local address | Browser check |
|---|---|---|---|
| 01-http-video | Generate the clip below, then `python server.py` | http://127.0.0.1:8000/ | `python check_browser.py` with server running |
| 02-ffmpeg | `python lab.py` | Writes reports locally | Inspect measured outputs |
| 03-hls | `python pack.py`, then `python serve.py` | http://127.0.0.1:8030/ | `python check_hls_browser.py` |
| 04-websocket | `python app.py` | http://127.0.0.1:8040/ | `python check_ws_browser.py` |
| 05-watch-party | `python package_vod.py`, then `python party.py` | http://127.0.0.1:8050/ | `python check_party.py` and `node test_sync.js` |
| 06-live-streaming | `python live_app.py`, then click Start | http://127.0.0.1:8060/ | `python check_live_browser.py` |

P0.1 fixture command for either shell:

~~~sh
ffmpeg -v error -nostdin -n -f lavfi -i testsrc2=size=320x180:rate=24 -t 10 -c:v libx264 -threads 2 -pix_fmt yuv420p -movflags +faststart clip.mp4
~~~

Run `python -m unittest -v` separately in each directory after preparing
its media. For the live measurements leave the P0.6 application running
with the broadcast idle, then run `python endurance_test.py` followed by
`python report.py` in a second terminal.

## Troubleshooting and shutdown

- If the Python launcher fails, run the detection block again and verify
  the selected executable reports 3.12. Recreate the virtual environment
  if it was built using another version.
- If encoding fails, check `ffmpeg -encoders`, `ffmpeg -filters` and
  `ffmpeg -protocols`. Ensure ffprobe comes from the same build and
  discoverable fonts are installed.
- For missing manifests or clips, run the relevant preparation command
  from the lab directory. In P0.6 open diagnostics and click Start.
- For browser failures confirm HLS.js was restored locally. Use the default
  HLS.js player for P0.6 measurements. A native player may hide seekable
  bounds. If playback requires a gesture, click Play.
- If a port is occupied, identify the listener first. P0.1 uses port 8000,
  which is reserved in some cloud environments. Its browser regression can
  run against an ephemeral loopback port with the test URL adjusted.
- Use Ctrl+C to stop local servers. P0.6 Stop ends the broadcast,
  while Ctrl+C also shuts down the origin. Verify both FFmpeg workers
  exited before removing a leftover session directory after a hard crash.
  Keep generated media, evidence, virtual environments and node_modules
  outside Git.

# P1.1 application

Keep two terminals open. From repository root on Linux:

~~~sh
cd apps/api
UV_CACHE_DIR=/tmp/streamx-uv uv sync --locked --python 3.12
uv run --locked python -m app
~~~

In a second terminal from repository root:

~~~sh
cd apps/web
npm ci --ignore-scripts
npm run dev
~~~

Open http://127.0.0.1:3000/, /diagnostics on the same origin, and
http://127.0.0.1:8100/docs. If 3000 is occupied append
`-- --port 3011` to the dev command. Set STREAMX_API_URL for a different
API port. The API environment example lists supported variables.
Use Ctrl+C in both terminals to stop the services.

On Windows from the repository root, reuse the Python detection block
above through the line that sets `$streamxPython`. In the API terminal:

~~~powershell
Set-Location apps/api
uv sync --locked --python $streamxPython
& .\.venv\Scripts\python.exe -m app
~~~

In a second PowerShell terminal:

~~~powershell
Set-Location apps/web
npm.cmd ci --ignore-scripts
npm.cmd run dev
~~~

Verify using the same addresses. Windows execution is pending.
With Docker Compose, use `docker compose -f infrastructure/compose.yaml
up --build` and `docker compose -f infrastructure/compose.yaml down`.
The optional database profile starts an internal development PostgreSQL
instance. Its volume contains no application schema. Compose needs
registry access to build images. Local API and web ports must be free.

Run pytest, Ruff and mypy through uv in apps/api. In apps/web run
npm run lint, npm run build and npm run typecheck. With both servers
running, execute apps/web/tests/browser.py with the API virtualenv's
interpreter from repository root. Playwright can use system Chromium
or an installed compatible browser. Set STREAMX_WEB_URL for alternate
ports. STREAMX_EVIDENCE enables screenshots and the OpenAPI UI check.
