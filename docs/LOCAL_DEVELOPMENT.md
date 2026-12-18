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
For Docker Compose, follow [Phase 1 release startup](#phase-1-release-startup-with-compose).

Run pytest, Ruff and mypy through uv in apps/api. In apps/web run
npm run lint, npm run build and npm run typecheck. With both servers
running, execute apps/web/tests/browser.py with the API virtualenv's
interpreter from repository root. Playwright can use system Chromium
or an installed compatible browser. Set STREAMX_WEB_URL for alternate
ports. STREAMX_EVIDENCE enables screenshots and the OpenAPI UI check.

## P1.2 PostgreSQL

Use PostgreSQL 17.10 locally. Reuse the PowerShell Python detection
block above through the assignment of `$streamxPython`. On Linux use
`uv sync --locked --python 3.12` in apps/api. On Windows use
`uv sync --locked --python $streamxPython`. Node 24 is needed for the
fixture consistency test. A native PostgreSQL alternative is supported
if it has loopback networking and a dedicated local role and databases.

For Compose set `STREAMX_DEV_DB_PASSWORD` in the shell or an ignored
Compose environment file. Choose your own local password. From the
repository root start the internal database:

~~~sh
docker compose -f infrastructure/compose.yaml --profile database up -d --wait postgres
docker compose -f infrastructure/compose.yaml exec postgres pg_isready -U streamx -d streamx
~~~

These Docker commands also work in PowerShell. The Compose volume
survives `docker compose -f infrastructure/compose.yaml --profile database down`.
PostgreSQL is internal to the Compose network. To use the Compose API
with it, set STREAMX_COMPOSE_DATABASE_URL to a Psycopg URL with hostname
postgres, port 5432 and database streamx. Percent-encode characters in
the credentials when forming the URL. Then follow the release startup sequence below. Apply migrations before
starting the web service so the API readiness probe can succeed.

For a verified native API workflow, use a native PostgreSQL service or
a separate database container whose port is published to loopback only.
Create distinct development and test databases, e.g. streamx_dev and
streamx_test. A database owner can use `createdb streamx_dev` and
`createdb streamx_test` with their normal local PostgreSQL connection.
Use an owner connection for migrations. In another deployment grant
the app only CONNECT, USAGE and required table permissions. Keep
passwords outside Git and avoid shell history or logs with URL values.

In apps/api, after supplying your development URL through an approved
local secret mechanism, use the following Linux workflow.

~~~sh
# STREAMX_DATABASE_URL is set to your development database Psycopg URL.
uv run --locked alembic upgrade head
uv run --locked alembic current
uv run --locked alembic check
uv run --locked python -m app.db.seed
# STREAMX_TEST_DATABASE_URL points to a separate empty *_test database.
uv run --locked pytest -q
uv run --locked python -m app
~~~

PowerShell in apps/api with the same URL variables set via
`$env:STREAMX_DATABASE_URL` and `$env:STREAMX_TEST_DATABASE_URL`:

~~~powershell
uv run --locked alembic upgrade head
uv run --locked alembic current
uv run --locked alembic check
uv run --locked python -m app.db.seed
uv run --locked pytest -q
uv run --locked python -m app
~~~

Start the frontend as in P1.1 and visit /diagnostics. The test harness
requires a database name ending in _test with an empty public schema
or an empty Alembic version table. It upgrades, checks, downgrades and
re-upgrades the test database. Never run downgrade against development
data. Readiness distinguishes unconfigured URL, database failure or
missing migration. Restart FastAPI after editing its database settings.

To back up and restore a local Compose development volume, use a new
restore database. The dump is written inside the container and
transferred with Docker cp, avoiding PowerShell binary redirection.

~~~sh
docker compose -f infrastructure/compose.yaml exec -T postgres pg_dump -U streamx -Fc -f /tmp/streamx.dump streamx
docker compose -f infrastructure/compose.yaml cp postgres:/tmp/streamx.dump ./streamx.dump
docker compose -f infrastructure/compose.yaml exec -T postgres createdb -U streamx streamx_restore
docker compose -f infrastructure/compose.yaml cp ./streamx.dump postgres:/tmp/streamx-restore.dump
docker compose -f infrastructure/compose.yaml exec -T postgres pg_restore -U streamx --exit-on-error -d streamx_restore /tmp/streamx-restore.dump
~~~

Protect backups like database data. Use Ctrl+C for native services or
Compose down for containers. Windows commands are documented, with
validation performed on Linux.

## P1.3 authentication

Read [authentication](AUTHENTICATION.md#reproduction-and-testing) after
setting up PostgreSQL. On Linux run
`STREAMX_COOKIE_SECURE=0 uv run --locked python -m app` in apps/api
after applying the migration. In PowerShell set
`$env:STREAMX_COOKIE_SECURE = "0"` before running the same uv command.
For an alternate web port set STREAMX_ORIGINS to its exact loopback
origin before starting the API. Keep the browser on a single hostname.
Open /register on the Next.js server to create a fictional account.

## P1.4 catalogue

Use the PostgreSQL and Python 3.12 setup above. Apply the migration and
seed in apps/api.

~~~sh
uv sync --locked --python 3.12
uv run --locked alembic upgrade head
uv run --locked alembic check
uv run --locked python -m app.db.seed
STREAMX_COOKIE_SECURE=0 uv run --locked python -m app
~~~

In PowerShell, use the Python detection block through the assignment of
`$streamxPython`. In apps/api use `uv sync --locked --python $streamxPython`,
then run the same three migration and seed commands. Set
`$env:STREAMX_COOKIE_SECURE = "0"` for loopback HTTP, and start with
`uv run --locked python -m app`. Use the existing PostgreSQL environment
variables with a locally configured database. For tests, set
STREAMX_TEST_DATABASE_URL to an empty disposable PostgreSQL test database.

In a second terminal run `npm run dev` in apps/web (PowerShell uses
`npm.cmd run dev`). Set STREAMX_API_URL for a different API port and
STREAMX_ORIGINS on the API for a different web port. Open the local
catalogue or FastAPI /docs. Use Ctrl+C to stop each server.

For Playwright with both servers running, execute
`apps/api/.venv/bin/python apps/web/tests/catalogue_browser.py` from
repository root. The equivalent PowerShell interpreter is
`apps\api\.venv\Scripts\python.exe`. Set STREAMX_WEB_URL and
STREAMX_CATALOGUE_API when using alternate ports. For optional visual
evidence set STREAMX_CATALOGUE_EVIDENCE to a directory outside the repo.
The opt-in metadata probe uses STREAMX_CATALOGUE_PROBE_URL only on
the dedicated loopback streamx_p14_browser database with disposable
seeded data. The probe restores the changed name in finally.

## P1.5 playback

See [media delivery](MEDIA_DELIVERY.md) for Linux and PowerShell commands,
synthetic FFmpeg generation, registration and the second loopback origin.
Keep port 8175 free when running the automated backend playback tests.
From `apps/api` set `STREAMX_TEST_DATABASE_URL` to an empty disposable
PostgreSQL database and run `uv run --locked pytest -q`.

## Phase 1 release startup with Compose

From the repository root on Linux:

~~~sh
export STREAMX_DEV_DB_PASSWORD="$(openssl rand -hex 24)"
export STREAMX_COMPOSE_DATABASE_URL="postgresql+psycopg://streamx:$STREAMX_DEV_DB_PASSWORD@postgres:5432/streamx"
export STREAMX_COOKIE_SECURE=0
export STREAMX_API_USER="$(id -u):$(id -g)"
export STREAMX_HOST_MEDIA_ROOT="$(pwd)/apps/api/local-media/private"
mkdir -p -m 700 "$STREAMX_HOST_MEDIA_ROOT"
compose() { docker compose -f infrastructure/compose.yaml --profile database "$@"; }
compose build
compose up -d --wait postgres
compose run --rm --no-deps api .venv/bin/alembic upgrade head
compose run --rm --no-deps api .venv/bin/alembic check
compose run --rm --no-deps api .venv/bin/python -m app.db.seed
compose up -d --wait
curl --fail http://127.0.0.1:8100/api/v1/ready
~~~

Use a fresh local database for the generated credential. Reuse the original
credential on subsequent starts with the same volume. Open the web
application at http://127.0.0.1:3000. The cookie override applies to loopback
HTTP development. The API readiness probe checks PostgreSQL and the schema
revision. PostgreSQL persists in a named volume and authorized media persists
in the host directory, mounted read-only in the API. Use `compose down` to
stop the stack and retain the database volume.

If your verified network uses a private certificate authority, set
`STREAMX_BUILD_CA_BUNDLE` to a trusted PEM bundle and add
`-f infrastructure/compose.build-trust.yaml` after the base file in the
Compose function. For example the tested Linux cloud bundle was
`/etc/ssl/certs/ca-certificates.crt`. BuildKit mounts it for dependency
installation only. The images retain normal TLS verification. Keep
credentials and private keys out of CA bundles, build contexts and Git.

To use the host media operator commands with the Compose database, add
`-f infrastructure/compose.registration.yaml` and run `compose up -d --wait
postgres`. The override publishes the database on loopback port 15436.
In the host API shell set `STREAMX_DATABASE_URL` using the same database
credential and host `127.0.0.1:15436`. Set `STREAMX_MEDIA_ROOT` to the
absolute host media root above. Follow [synthetic registration and playback](MEDIA_DELIVERY.md)
using the native tools. Enable `STREAMX_DEMO_REMOTE=1` in both the Compose
API environment and the host operator shell to test the independent loopback
media origin. Recreate PostgreSQL without the registration override after
registration to remove the host port. The volume is retained.

Back up the database with the commands above and back up the private media
directory separately. A PostgreSQL dump contains metadata, accounts and
viewing history. Restore into a separate database to verify a backup.
Compose startup and the media workload were tested on Linux. Windows
execution remains unverified.

## P2.1 administration

Run `uv sync --locked` and `uv run alembic upgrade head` in `apps/api`.
Use an existing administrator account and open `/admin`. Set
`STREAMX_TMDB_TOKEN` only in the API environment. Before enabling live
TMDB data, review the official [attribution guidance](https://developer.themoviedb.org/docs/faq),
place an approved unaltered logo at `apps/web/public/art/tmdb-approved.svg`,
and build the web app with `NEXT_PUBLIC_STREAMX_TMDB_LOGO=1`. Verify the
approved logo renders before setting `STREAMX_TMDB_ATTRIBUTION_READY=1`
in the API environment. Live calls require that operator confirmation.
The UI credits JustWatch and links to TMDB watch pages. See the
[watch-provider attribution requirements](https://developer.themoviedb.org/reference/movie-watch-providers).
The official v3 [movie](https://developer.themoviedb.org/reference/movie-details),
[TV](https://developer.themoviedb.org/reference/tv-series-details) and
[season](https://developer.themoviedb.org/reference/tv-season-details)
contracts cover the endpoints used by the adapter.

For local uploads set the existing `STREAMX_MEDIA_ROOT`. For S3 select
Private S3 with a pre-created private bucket and set API-only
`STREAMX_S3_BUCKET`, `STREAMX_S3_ENDPOINT`, `STREAMX_S3_ACCESS_KEY`,
`STREAMX_S3_SECRET_KEY` and optionally `STREAMX_S3_REGION`. The optional
endpoint must use HTTPS or loopback HTTP in a lab. Store keys in an
ignored local environment file or inject them privately. Restart the
API after configuring the environment. Native Linux startup was used here.

Run `uv run pytest -q tests/test_ingest.py` with a disposable PostgreSQL
URL. Set `STREAMX_TEST_S3_ENDPOINT` to a loopback emulator to include the
S3 round trip. Browser evidence uses mocked provider data and a disposable
catalogue. Live TMDB credentials and official documentation access were unavailable.
Real S3 verification is pending. The automated round trip uses Moto.

## P2.2 media processing

Create a private staging directory separate from the served media directory.
Set `STREAMX_JOB_ROOT` to that directory for both the API and native worker.
Set the existing PostgreSQL URL and `STREAMX_MEDIA_ROOT` for both processes.
Apply `uv run alembic upgrade head`, then start the API normally and run
`uv run python -m app.jobs.worker` with `STREAMX_REDIS_URL` pointing to a
dedicated private Redis instance or database. Install FFprobe and FFmpeg for native workers.

With Compose, create writable host directories for `STREAMX_HOST_JOB_ROOT`
and `STREAMX_HOST_MEDIA_ROOT` for the configured `STREAMX_API_USER`.
Start with the `database` and `processing` profiles, using the P1.8 startup
sequence. Build the worker image alongside the API and web images. Scale the
worker service for more concurrency. Each process handles one job at a time
and stops claiming new jobs on SIGTERM. Redis is internal and has AOF
persistence. Worker media and staging mounts are writable. The API media
mount remains read-only.

The worker image installs FFmpeg and FFprobe. For local
testing, the native worker can use a loopback Redis instance and a shared
host staging directory. Keep the staging root private. The queue reserves
at most 128 staged jobs and 1 GiB. Dead jobs occupy quota until discarded or
successfully retried. Cancellation prevents publication, while an already
running validator can finish or reach its timeout. PostgreSQL and private
storage do not share a commit. A hard crash after a file or object write
can leave an unreferenced staged file or private output even when the job
recovers. After workers stop, reconcile the staging directory and object
store against job and registered asset records before removing orphans.

For targeted tests set `STREAMX_TEST_REDIS_URL` to disposable loopback Redis
and use the ordinary disposable PostgreSQL URL. Run `uv run pytest -q
tests/test_media_jobs.py tests/test_ingest.py`. The optional Moto S3 test
uses its existing environment setting.

## P2.3 private renditions

Upgrade to migration `0008_private_renditions` and restart the API and worker.
Select **Generate private bitrate renditions** in the upload form.
`STREAMX_RENDITION_HEIGHTS` accepts a comma-separated subset of
`360,480,720,1080`. The defaults use 800, 1400, 2800 and 5000 kbps video
targets respectively at 24 fps. Oversized profiles are skipped. A source
below the lowest configured height is rejected. Use the existing H.264/AAC
MP4 ingest profile with square pixels and no rotation. The encoder retains
up to eight audio tracks, converts supported text subtitles to MP4 text,
and creates one JPEG thumbnail.

A rendition job accepts up to ten minutes of source video, budgets 240 seconds for
encoding and validation, and caps a rendition at 128 MiB and the combined
video output at 384 MiB. FFmpeg uses two threads for video. Each Compose
worker is limited to two CPUs and 1 GiB RAM. The worker polls the job lease
during encoding and stops the active FFmpeg process on cancellation.
Local outputs live under the private media root. S3 outputs use a dedicated
private prefix. After a hard crash the worker reconciles the journaled
attempt after its 15-minute grace period. The public player still uses the
original registered source.

The targeted suite is `uv run pytest -q tests/test_renditions.py
tests/test_media_jobs.py` with the existing test PostgreSQL and Redis
settings. Set `STREAMX_TEST_S3_ENDPOINT` to include the local Moto S3 test.

## P2.4 adaptive HLS

Apply `uv run alembic upgrade head` and restart the API and Redis worker.
In **Administration**, queue an authorized synthetic MP4 with **Generate
adaptive HLS and bitrate renditions** enabled. Expand the completed job's
rendition summary and start a new playback session for the published title.
The same upload path works with local or configured private S3 storage.

The browser test uses a fresh seeded loopback database ending in `_test`
and a synthetic MP4 at least 40 seconds long and at least 720p. Run
`uv run --directory apps/api python ../web/tests/adaptive_browser.py` from
the repository root after starting the API, web application and worker.
Set `STREAMX_WEB_URL`, `STREAMX_INGEST_BROWSER_DATABASE_URL` (Psycopg URL
without the SQLAlchemy driver suffix) and `STREAMX_INGEST_BROWSER_MP4`.
In PowerShell use `$env:NAME = "value"` for the same variables and command.

## P3.1 private rooms

Apply `uv run alembic upgrade head` from `apps/api` and configure
`STREAMX_ROOMS_REDIS_URL` on each API instance. For native development use
a private Redis URL, such as `redis://127.0.0.1:16379/1`. The Compose
`processing` profile already provides Redis, with room keys in database 1
and job keys in database 0 by default. Configure the same Redis instance
for all room API processes.

The browser connects to the configured API port on the same hostname as
the web app, so the login cookie can authenticate the upgrade. Set
`STREAMX_ROOMS_SOCKET_PORT` on the Next.js server if the browser-facing API
port differs from 8100. Allow the exact web URL in `STREAMX_ORIGINS`.
Use WSS when the web page uses HTTPS, with TLS termination that forwards
WebSocket upgrades. The local Compose setup binds to loopback.

Start with a published synthetic playable. Open its **Host a watch party**
link and create a room. Share the invitation code privately and join from
a separate signed-in account under **Watch parties**. Set
`STREAMX_TEST_ROOMS_REDIS_URL` to disposable loopback Redis and use the usual
disposable PostgreSQL database for `uv run pytest -q tests/test_rooms.py`.
Use `$env:NAME = "value"` to set the same variables in PowerShell.

Production WSS remains unverified. The current Origin validator and Compose
bindings are loopback-only. A production rollout requires an explicit
public-Origin policy, a TLS endpoint that forwards upgrades and preserves
Origin, secure cookies, and proxy timeouts that accommodate room heartbeats.
Verify those settings together before exposing room traffic. Redis Pub/Sub
channels are shared across logical databases. The `streamx:rooms:v1:`
channel namespace, separate from media-worker stream names, prevents
collisions inside this deployment. Use separate Redis instances or
deployment-specific isolation for untrusted environments.

### Synchronized playback

After applying migration `0011_room_playback`, each member selects
**Start playback** inside the room. The host uses **Play for everyone**,
**Pause for everyone** or **Seek for everyone**. If the browser blocks
autoplay, select **Enable synchronized playback**. Keep API and database
clocks synchronized. The web server accepts `STREAMX_ROOMS_DRIFT_MS`
(default 400, valid range 100–2000). Drift checks run about every 350 ms.
Playback accuracy depends on the network, browser and media buffering.
The room uses 1× playback. Native local transport changes are corrected
against the room timeline and never become room commands.

To reproduce the two-instance Chromium test, run two web/API pairs with a
shared PostgreSQL database and private room Redis. Register a synthetic
local HLS source for `the-last-monsoon` and an MP4 source for `ember-line`.
Set `STREAMX_WEB_URL` and `STREAMX_SECOND_WEB_URL` to the two web origins
and run `uv run --directory apps/api python ../web/tests/sync_browser.py`.

For the adaptive-only variant, set `STREAMX_SYNC_ADAPTIVE=1` and register
the three-rendition adaptive demo for `the-last-monsoon` with English
and Spanish AAC tracks and a WebVTT subtitle track.

### Room collaboration

Apply migration `0012_room_collaboration` before restarting the API.
`STREAMX_ROOM_CHAT_RETENTION_SECONDS` defaults to 28800 and is clamped to
60–28800. History reads hide expired rows. Sends remove expired rows and
enforce the room cap. To physically remove expired data from idle and
closed rooms, schedule `uv run python -m app.rooms.chat` from `apps/api`.
Each invocation deletes up to 500 eligible messages and their reports.
Host review is room-local. There is no central moderation queue.

Use the same two local web/API pairs as the synchronized playback check
and run `uv run --directory apps/api python ../web/tests/collaboration_browser.py`.

### Room recovery, proxy upgrades and telemetry

Use `STREAMX_ROOMS_SOCKET_PORT=same-origin` on the web server when a
same-origin reverse proxy forwards `/api/v1/rooms/{uuid}/socket` to the API.
For an HTTP/1.1 upstream, forward the Upgrade and Connection headers and
preserve Origin and cookies. Set an idle timeout greater than 45 seconds
and terminate WSS with a trusted certificate. The API still validates
explicit loopback origins. Production public-origin policy, production
TLS termination and external deployment remain outside this milestone.

Structured room events report close reason, socket lifetime, snapshot
counts, cleanup counts and bounded client-sampled correction metrics.
These events contain no tokens, room identifiers, playback URLs or message
bodies. Uvicorn and reverse proxies can log upgrade paths separately.
Apply an access-log policy that omits room paths for private deployments.
Browser timing and drift samples describe local observations only.

For the restart test use two Next.js instances on ports 13060 and 13061,
pointed at API ports 18160 and 18161. Use a disposable PostgreSQL database
with the synthetic local HLS fixture for `the-last-monsoon`. Start Redis
with `docker run -d --name streamx-p34-recovery-test -p
127.0.0.1:19034:6379 redis:7.4.8-alpine` and set the room Redis URL to
`redis://127.0.0.1:19034/1`. Set `STREAMX_RECOVERY_REDIS_CONTAINER` to
that container name, allow both web origins, and run
`uv run --directory apps/api python ../web/tests/recovery_browser.py`.
The harness starts and restarts the two APIs and stops and starts the
dedicated Redis container. Remove the container afterward.

### Phase 3 release smoke check

Follow the [Compose startup sequence](#phase-1-release-startup-with-compose)
and enable both the `database` and `processing` profiles. Create writable
host media and staging directories before starting the worker. Verify
`compose ps`, `GET /api/v1/ready` and the `/rooms` page. To exercise a
local restart, run `compose restart api redis`, wait for the services to
be healthy and verify the API and room page again. Leave the database and
media volumes in place during restart checks.

## P4.1 authorized live ingest

Create a private writable live directory and set `STREAMX_HOST_LIVE_ROOT`.
Use the usual development database, migration and cookie settings. Add
the `live` profile to Compose, build `api web live`, apply
`alembic upgrade head` and start the services. Enable the existing
`processing` profile as well if you want the media workers and rooms.
The optional build-trust override also supports the live image.

In **Administration → Manage live channels**, create and publish a
channel, attest to your rights and schedule a broadcast. Publish to
`rtmp://127.0.0.1:1935/live/` followed by the displayed publisher path.
An alternate host port can be configured with
`STREAMX_COMPOSE_RTMP_PORT`. The endpoint is loopback-only. Keep the
publisher path out of screenshots, logs, shell history and Git.

For synthetic publishing, append the approved path via a temporary
shell variable and use FFmpeg:

```bash
read -rs PUBLISH_PATH
ffmpeg -v error -nostdin -re -f lavfi -i testsrc2=size=640x360:rate=24 \
  -f lavfi -i sine=frequency=440:sample_rate=48000 -t 30 \
  -c:v libx264 -preset ultrafast -tune zerolatency -g 48 -c:a aac \
  -f flv "rtmp://127.0.0.1:1935/live/${PUBLISH_PATH}"
unset PUBLISH_PATH
```

In PowerShell use `Read-Host -MaskInput` for the path and put the FFmpeg
arguments on one line. Use **Live TV** from a signed-in viewer account.
Revoke and stop the broadcast from the admin page. The fixed 360p profile
uses two-second segments, a six-segment playlist, a one-hour runtime bound
and container CPU, memory and PID limits. Live output is temporary.
Publisher transport is plain RTMP on trusted loopback. External RTMPS,
horizontal scale, adaptive live video and production ingest are unverified.

The publisher credential is a short-lived bearer secret. Plain RTMP
exposes it to anyone able to observe the ingest connection. Use only
trusted loopback publishing. CLI publisher arguments can also expose it
to sufficiently privileged local processes. Per-request authorization
blocks future playlist and segment requests after revocation. Bytes
already buffered by a viewer cannot be revoked. Media becomes unavailable
if the encoder heartbeat is stale. Interrupted claimed broadcasts require
a new schedule and key. Keep just one live worker per database and use
container limits for untrusted media parsing.

### P4.2 adaptive live playback

Set `STREAMX_LIVE_ADAPTIVE=1` for the Compose live service to enable the
aligned 240p/360p ladder. The default remains one 360p rendition. Use
synthetic or authorized audio and video as in P4.1. Live TV shows current
broadcast availability, a LIVE indicator near the edge, and a Go live
control. Chromium uses the existing HLS.js dependency. Native HLS support
depends on the device and browser.

Each media playlist rolls independently through a six-segment window,
with program date-time and strictly increasing segment numbers. Published
broadcast IDs are immutable for one timeline. Restart ingest with a new
credential and broadcast instead of resetting an existing playlist. The
48 MiB output cap applies to the complete broadcast directory. Adaptive
mode shares the same CPU, memory and PID limits and is optional on slower
hosts. No database migration is required.

For the two-viewer Chromium exercise, run the isolated `streamx-p42-test`
Compose project with the RTMP host port at 11935 and adaptive mode enabled.
Set `STREAMX_WEB_URL` and `STREAMX_TEST_LIVE_ROOT`, then run
`uv run --directory apps/api python ../web/tests/live_rolling_browser.py`.
The script creates a local test administrator and publishes synthetic media.

If the initial broadcast reaches Failed before producing HLS, schedule a
new broadcast and use its new publisher key. The local checkpoint observed
an intermittent first-publish failure after a cold relay start. Root cause
and production ingest reliability remain unverified.

### P4.3 Guide, DVR and replay

Apply the latest migrations and start the existing database, live and
processing Compose profiles. In the root `.env` on Linux or Windows
PowerShell, set `STREAMX_LIVE_DVR_SECONDS=18` and
`STREAMX_LIVE_DVR_MIB=48` before recreating the live service. The accepted
ranges are 12–120 seconds and 8–48 MiB. The effective window uses whole
two-second segments and may be shortened by the storage budget.

In Admin → Live, select a channel and add a program using local times.
Schedule an authorized synthetic broadcast with replay retention enabled.
In Live TV, open the guide and then watch to try Pause, Rewind, Resume and
Go live. Stop the broadcast and refresh the admin channel list. Approve the
retained excerpt with an existing VOD playable ID, provenance and a rights
attestation. Run the processing worker to validate and register the clip.

Replay capture uses at most 15 retained segments and 16 MiB per excerpt, with
128 MiB total private archive storage and a 24-hour approval deadline.

Before upgrading a Phase 4 installation, back up PostgreSQL and the private
media store. Apply migration `0014_live_guide_replay` before starting the
live profile. Keep RTMP loopback-only in development. After a failed
broadcast, schedule a replacement and use its newly issued credential.
