# Development progress

Original handoff (historical): architecture planned, no implementation verified. Eraser reference exists; all application code, tests, infrastructure and deployment remain to be implemented. Do not claim previous code or tests exist. If repository inspection finds existing work, reconcile this status with evidence.

| Phase | Status |
|---|---|
| Architecture/specification | Initial draft prepared |
| P0 | P0.1–P0.5 merged. P0.6 implemented and validated locally. Consolidated release pending PR review and verification on merged main. |
| P1 | P1.1 foundation implemented locally, pending review |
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
P0.4 was authorized separately after this checkpoint.

Final checkpoint: all 22 Python tests, P0.1 Chromium playback on an ephemeral
loopback port, both HLS playback paths and the native failure checks passed
again. A clean offline npm ci in a temporary directory reproduced the served
HLS.js bundle byte for byte. Verified Apache-2.0 in the installed license.
`npm audit --registry=https://registry.npmjs.org --cache /tmp/streamx-npm --ignore-scripts --json`
reported zero known vulnerabilities for this npm dependency tree. This check
does not cover system tools, Python packages or unpublished vulnerabilities.

## 2026-12-15 · P0.4 complete (cloud machine date)

Local phase-0.4 started at b5076a9 and fast-forwarded to 215d3ea. See the [WebSocket lab](../experiments/04-websocket/README.md)
and ADR-015. Linux, Python 3.12.14, Chromium 156. Existing local dependencies
were sufficient. No remote services or media integration.

- In experiments/04-websocket, `python3 app.py` and
  `curl -fsS http://127.0.0.1:8040/health` returned status ok and zero clients.
- `python3 -m unittest -v` in each lab passed 7, 9, 6 and 14 tests respectively.
  P0.4 included eleven loopback integration cases, a duplicate registration test and two simulated
  writer/queue cases. Shutdown returned 1012 and stale cleanup returned 4001.
- `python3 check_ws_browser.py` captured three 101 upgrades on loopback
  port 53239 with WebSocket version 13. Both contexts exchanged messages.
  Dropping a pong triggered close 4001, a scheduled 266 ms retry and a fresh
  ID. A new message arrived after reconnect. User close 1000 stayed closed
  for the 1.1-second observation window. Test timing uses a 900 ms heartbeat.
- The two browser contexts measured 12.00 ms and 13.20 ms for individual
  application echo round trips. The inspector, clear control, malformed
  message handling, literal HTML display and a 390 px layout were checked.
  Screenshots are regenerated in the ignored lab screenshots directory.
- P0.1 browser script passed against a temporary server on port 43633
  with only its URL adjusted in memory. P0.3 `python3 check_hls_browser.py`
  passed native playback, HLS.js and both controlled failure cases.
- From experiments, `/tmp/streamx-tools/bin/ruff check .`,
  `/tmp/streamx-tools/bin/ruff format --check .`,
  `PYTHONPATH=/tmp/streamx-tools python3 -m mypy --strict .`,
  `python3 -m compileall -q -x 'node_modules|.venv' .` and
  `node --check 04-websocket/client.js` passed.

Windows setup and other browsers remain unverified. No blocking application
defect observed. Stop the process and revert only this lab and documentation
to roll back. P0.5 was authorized separately after this checkpoint.

Final checkpoint after PR #3 merged: all 36 tests and the P0.1, P0.3 and
P0.4 browser checks passed again. P0.4 recorded 13.40 ms and 14.60 ms echo
round trips and a scheduled 468 ms retry. A separate 30-iteration check
cancelled sessions with blocked test readers and writers. Each removed its
peer, awaited close once and restored the baseline asyncio task set.

`python3 -m pip check` passed. The 17 Linux pins matched installed versions.
PyPI release JSON listed no active advisories for the 18 pinned versions,
including Windows-only Colorama. This metadata check excludes unpublished
issues, browser binaries and OS packages. Windows was not run.

## 2026-12-15 · P0.5 complete (cloud machine date)

Local phase-0.5 from a184e5e. [Watch party lab](../experiments/05-watch-party/README.md)
and ADR-016. Linux, Python 3.12.14, FFmpeg/FFprobe 7.1.5, Chromium 156 and
Playwright 1.62.0. From experiments/05-watch-party:

- `npm ci --offline --cache /tmp/streamx-npm --ignore-scripts --no-audit --no-fund`
  restored pinned Apache-2.0 hls.js 1.6.13. Python pins were already available.
- `python3 package_vod.py` generated 60 seconds of 640×360 timecoded
  H.264/AAC. All 30 independent two-second segments passed validation.
- `python3 -m unittest -v` passed 12 lab tests including real sockets,
  fixed-clock state transitions, seat recovery, separate server instances
  and independent decoding. `node test_sync.js` passed all math assertions.
- `python3 check_party.py` used four isolated contexts. An early buffering
  check sampled before the host had settled. The final check holds part25.ts
  while the host plays past 51 seconds. A second issue involved sending a
  seek before the host received its previous acknowledgement. The dashboard
  now waits for the correlated response. The expanded browser run passed.
  It verified guest rejection, late join, one simulated autoplay rejection
  and user gesture, interrupted guest and host sockets, isolated rooms,
  explicit leave, restart, end and replay.
- Each context fetched a playlist independently. Successful TS responses
  including repeats were 50 (host), 23 (HLS.js guest), 40 (late viewer)
  and 7 (isolated room). The guest had readyState 1 during the controlled
  1.2 s request hold. A 1.321 s lag triggered a seek. A separate induced
  lag measured 342 ms at correction and used 1.05× then returned to 1×.

Maximum absolute player error in ms, five samples per tab per settled window
spaced about 120 ms apart relative to its own server estimate. Dashes mean
unsampled. The 250 ms target is local and applies after convergence.

| Window | Host | Guest | Late viewer |
|---|---:|---:|---:|
| Playing | 53.57 | 41.86 | — |
| Pause | 38.17 | 0 | — |
| Forward to 36 s | 0 | 0 | — |
| Back to 4 s | 0 | 0 | — |
| Late admission | 54.49 | 41.37 | 81.09 |
| Guest reconnected | 54.63 | 99.32 | 81.06 |
| Buffer recovery | 57.77 | 56.59 | 61.85 |
| Rate recovery | 55.92 | 59.55 | — |

- `python3 record_demo.py` produced a silent 11 s paired browser capture.
  Screenshots, observations and capture are ignored in evidence/. The
  recording is a separate run, not a simultaneous timing measurement.
- `python3 party.py` served port 8050. A 390 px Chromium viewport had
  no horizontal overflow. After leave, GET /health returned zero rooms
  and zero connections.
- Earlier labs passed 7, 9, 6 and 14 unittest cases respectively. P0.1
  check_browser.py used an in-memory URL adjustment to port 45005.
  P0.3 check_hls_browser.py and P0.4 check_ws_browser.py passed.
  From experiments, `/tmp/streamx-tools/bin/ruff check .`,
  `/tmp/streamx-tools/bin/ruff format --check .`,
  `PYTHONPATH=/tmp/streamx-tools python3 -m mypy --strict .`,
  `python3 -m compileall -q -x 'node_modules|.venv' .` and Node syntax
  checks on both new browser scripts passed.

No Windows, Safari, WAN or physical display validation. To roll back,
stop the server and revert only this lab and documentation. P0.6 local
synthetic live ingest is proposed, subject to separate approval.

### P0.5 final checkpoint

All 48 Python tests passed (7, 9, 6, 14, 12), along with Node assertions,
Ruff checks and formatting, strict mypy and Chromium checks for P0.1
(ephemeral loopback port), P0.3, P0.4 and P0.5. Manual reconnect now waits
for socket cleanup after explicit leave. The expanded browser test verified
that reconnect returned to the lobby. Ten two-peer create/join/leave cycles
ended with zero rooms and zero connections at /health.

Final check_party.py run, maximum absolute error in milliseconds using
the five-sample method above. Each tab estimates server time independently.
These settled windows exclude stalls and do not measure display-to-display
skew or guarantee performance on other networks.

| Window | Host | Guest | Late viewer |
|---|---:|---:|---:|
| Playing | 54.85 | 41.34 | — |
| Paused | 37.16 | 0 | — |
| Forward and backward seeks | 0 | 0 | — |
| Late admission | 56.23 | 41.76 | 77.15 |
| Guest reconnected | 55.66 | 98.59 | 97.25 |
| Buffer recovery | 55.93 | 55.18 | 60.80 |
| Rate recovery | 82.28 | 54.59 | — |

A deliberate 1.2 s segment hold caused 1.326 s guest lag at corrective
seek. A separate 332 ms lag triggered 1.05× playback before returning to 1×.
PR #4 remained open at validation. Review P0.5 alone against a184e5e.

## 2026-12-16 · P0.6 local validation (cloud machine date)

Branch phase-0.6 based on 3632c04. [Live lab](../experiments/06-live-streaming/README.md)
and ADR-017. Linux, CPython 3.12.14, FFmpeg 7.1.5, Chromium and HLS.js
1.6.13. Existing Python pins and the local npm cache sufficed.

- From the lab run `npm ci --offline --cache /tmp/streamx-npm --ignore-scripts --no-audit --no-fund`.
  `python3 -m unittest -v` passed six tests. Piped FFprobe input lacks stream
  duration here. Check all 48 frame timestamps and preserve demux time base
  in the FFmpeg null output to avoid rounding errors. Seven separate decodes
  passed with first video PTS 1.421 through 13.421 s in two-second steps.
  part0.ts remained available at sequence 1 and returned 410 at sequence 4.
- `python3 check_live_browser.py` observed established loopback TCP
  42680 to 50785 in both FFmpeg processes. Live sequences 0, 2, 6.
  Viewer A received 15 playlists and 17 segments. Late B received 14 and 17.
  Holding B's segment left A progressing from 13.48 to 19.44 s. Go Live
  left 3.04 s to the edge. Killing the publisher (exit -9) ended ingest
  (exit 0), marked the session failed and both players reattached after
  explicit Restart. Stop reaped both replacement workers.
- `python3 live_app.py` plus `python3 endurance_test.py` ran 300.5 s.
  150 segments, sequence 0–144, nine retained. Sampled peak 2,397,237
  bytes, final 2,362,645. After 30 s sampled storage ranged from 2,346,470
  bytes to 2,397,237. Median combined FFmpeg CPU 9% of one core
  and RSS 85.52 MiB. One post-start wait of 1.77 s recovered without
  reattachment. No subsequent waiting event. Other local tests overlapped.
  This run preceded the extra file-count guard and native startup changes.
- `python3 report.py` generated measurements.md from ignored evidence.
  Eight two-viewer-run samples gave a 3.050 s median player-to-edge gap
  and 4.333 s estimated source-to-presentation delay. See the lab for
  methodology. No physical display, WAN or production endurance claims.
- Chromium native playback initially failed with a one-entry playlist.
  Waiting for three segments allowed playback at 390 px width. Chromium
  exposed no native seekable range. Use HLS.js for edge measurements.
  Windows and Safari remain untested.
- Earlier labs passed 7+9+6+14+12 Python tests, node test_sync.js and
  check_browser.py (ephemeral port in memory), check_hls_browser.py,
  check_ws_browser.py and check_party.py. New lab passed Ruff checks,
  formatting, Node syntax and strict mypy with untyped psutil imports
  explicitly marked. Stop the server and remove the new lab and its doc
  changes to roll back. Phase 1 requires separate approval.

## Phase 0 release readiness checkpoint

P0.1–P0.5 are in fetched main at 6bf8886. P0.6 and the consolidated
documentation passed local validation. The repeated run on the final
implementation reached 300.98 s with 149 completed segments and nine
retained. All 54 Python tests and the applicable browser checks passed.
See [final review](PHASE_0_FINAL_REPORT.md) for evidence and the
[local development guide](LOCAL_DEVELOPMENT.md) for setup. Release
readiness remains subject to PR review and verification on merged main.
Reserve v0.0.6 for that verified checkpoint.

## P1.1 application initialization

Branch phase-1.1 starts at verified main 6f67c95 after PR #6. GitHub
showed all six Phase 0 PRs merged. The prior sustained test reached
300.98 seconds, 149 segments and nine retained. All 54 original
Python tests passed again. No Phase 0 sources changed.

Next.js and FastAPI now provide an independently runnable application
foundation. Catalogue fixtures remain in TypeScript, with URL-backed
genre, industry, language, type, country and release-year filters.
The server-rendered diagnostics page displays a request ID returned by
the live API. Account and playback pages explicitly show availability
information. See ADR-018 and the catalogue and API guides.

Linux native workflow validated with Node 24.22.3 and Python 3.12.14.
The API passed six pytest cases, Ruff and strict mypy. Next.js
production build, strict TypeScript and ESLint passed. Chromium covered
routing, filters, sorting, search, mobile layout, detail pages and API
health. Generated evidence includes thirteen PNG views and a 37-second
MP4. Compose config validated, but the cloud build could not establish
trusted PyPI connectivity from the build network. GitHub Actions is
defined and awaits execution. Windows remains unverified.

### P1.1 final checkpoint

Fetched main at 6f67c95. All six experiment trees match main. Re-ran
the 54 Phase 0 Python tests and six API pytest cases, the synchronization
assertions, and Chromium checks for P0.1 and P0.3–P0.6. P0.1 ran at an
ephemeral port. The P1.1 Chromium workflow passed against a fresh
production build and FastAPI on separate loopback ports. It verified
industry scoping and reset, genre OR and combined filters, sorting,
search, refresh and browser history, mobile layout and backend health.
ESLint with zero warnings, TypeScript, Ruff and strict mypy passed.
The API suite still reports Starlette's httpx TestClient deprecation.

The API lock validated with uv and npm listed the exact frontend pins.
Official npm audit found zero advisories. PyPI release metadata found no
active advisories for the 29 locked registry releases. Frontend direct
packages use MIT except TypeScript (Apache-2.0). FastAPI and Pydantic
use MIT, Uvicorn BSD-3-Clause and Playwright Apache-2.0. The review
covers package metadata, not a complete license inventory or container,
browser and operating-system advisories. Staged files exclude actual
environment files, credentials, dependencies, caches and captures.
Example environment templates and original source artwork are tracked.

Compose configuration validates. A prior default Docker build could
not connect to files.pythonhosted.org, and a host-network retry failed
with UnknownIssuer. Container startup and the database profile remain
unverified. The verified workflow uses native Linux processes.
GitHub Actions results depend on an actual run for the submitted commit.

## P1.2 PostgreSQL foundation

PR #7 remained open and fetched main was 6f67c95. Work is on
phase-1.2 above P1.1 commit b1d9f21. The six experiment trees and
frontend fixture adapter match that baseline.

Validated PostgreSQL 17.10 on a loopback port with separate development
and test databases. The Compose database-only service reached healthy
on its private network. Alembic revision 0001_catalogue upgraded from
empty, downgraded the disposable test database, re-upgraded and passed
drift checks. Two seed executions produced 14 titles, 28 genre links,
15 declared audio links, 14 declared subtitle links, six seasons, six
episodes and 14 playables. Media assets and physical tracks remained
empty. Backup and restore to a fresh database returned 14 titles.
Database readiness returned HTTP 200 with ready state, and failure
and unconfigured conditions returned HTTP 503 in integration tests.

All 28 API tests passed, including 22 new cases. All 54 Phase 0 Python
tests, Node sync assertions, and browser regressions for P0.1 and
P0.3–P0.6 passed. P0.1 used an ephemeral port. The P1.1 browser workflow
passed against the production frontend with live database diagnostics.
Production build, ESLint, TypeScript, Ruff, strict mypy, compilation,
uv dependency compatibility and Git whitespace checks passed.

The API suite still emits the existing Starlette TestClient deprecation
warning. GitHub Actions was updated for isolated PostgreSQL testing.
It has not run for the uncommitted changes. The full Compose application
build and Windows workflow remain unverified. See DATABASE_SCHEMA.md
for the introspected table and constraint inventory.

### P1.2 final checkpoint

GitHub confirmed PR #7 merged at ed0f0b6. Fetched main and the local
P1.1 parent b1d9f21 have identical trees, so the P1.2 PR targets main
with only database milestone changes. All Phase 0 experiments and
the P1.1 fixture source remain unchanged.

The checkpoint ran all 82 Python tests, including the database suite
against a fresh disposable PostgreSQL 17.10 database. Upgrade,
downgrade, re-upgrade, drift, seed idempotency, constraints, request
rollback and readiness checks passed. The production build and
Chromium browser workflow with live PostgreSQL readiness passed, as
did the earlier browser regressions and Node sync assertions.
TypeScript, ESLint, Ruff, strict mypy, compilation and uv compatibility
checks passed. Starlette still reports its TestClient deprecation.

The Python lock resolved with uv. PyPI metadata returned no active
advisories for the 36 locked registry releases. Official npm audit
reported zero vulnerabilities. This covers package advisories and
does not audit bundled native code, container images or OS packages.
Vulnerability and license review used existing package registries and
metadata. Local credentials, environment overrides, backups, caches
and generated evidence remain outside Git. Docker database-only
operation was verified previously. Full application image builds and
Windows reproduction remain unverified.

## P1.3 authentication and secure sessions

Based on merged P1.2 at 67ca435. The six Phase 0 labs, P1.1 catalogue
source and P1.2 initial migration are unchanged. Alembic 0002_identity
upgraded the seeded PostgreSQL 17.10 development database with all 14
titles preserved. Disposable testing exercised empty upgrade, downgrade,
re-upgrade and drift checks. See ADR-020 and AUTHENTICATION.md.

All 89 Python tests passed (54 Phase 0 and 35 API, including seven new
identity cases). Phase 0 Chromium regressions and Node synchronization
assertions passed. Chromium catalogue and authentication workflows passed
against real local services. The auth run exercised independent sessions,
profile changes, reload, logout-all, public browsing and mobile layout.
The silent recording is 37 seconds. P0.1 browser verification used an
ephemeral loopback port.

PyPI metadata reported no active advisories for the 42 locked registry
releases. This excludes native binaries, operating systems and container
images. Docker Compose configuration was checked. Full application
container builds, Windows execution and CI for these uncommitted changes
remain unverified. The Starlette TestClient deprecation warning persists.
The cloud has no configured HTTP preview port or SSH forwarding tool.

### P1.3 final checkpoint

Re-ran all 89 Python tests on the P1.3 branch based on main at 67ca435.
A disposable seeded PostgreSQL database preserved the complete 14-title
row set through 0001 → 0002 → 0001 → 0002, with no schema drift. The
production build, lint, type checks and Chromium account and catalogue
flows passed. Phase 0 browser checks passed, with P0.5 and P0.6 rerun
serially after timing failures in the concurrent run. The original
experiment sources remain unchanged.

Reviewed the staged source and the recording capture flow. Checked
screenshots and one recording frame per second with OCR for credential
patterns. No matches were found. See AUTHENTICATION.md for audit scope.

## P1.4 persistent catalogue

P1.4 is based on P1.3 commit be5cadc. At preflight, PR #9 was open and
fetched main was 67ca435. Earlier experiments and migration files
0001_catalogue and 0002_identity remain unchanged.

PostgreSQL supplies public discovery, details and episode data through
the new FastAPI catalogue module. Revision 0003_public_catalogue adds
publication and nullable episode metadata. In a disposable clone of
0002_identity, upgrade, downgrade and re-upgrade preserved all 14
catalogue rows and three synthetic users. Alembic reported no drift.
Testing verified the seed preserves explicit unpublication on rerun.

123 Python tests passed (54 Phase 0, 35 previous API, 34 catalogue).
The Phase 0 browser workflows, synchronization assertions, legacy
catalogue and authentication browser workflows and P1.4 Chromium
verification passed. The browser saw a temporary PostgreSQL name
change on reload, and the probe restored it. A separate unresponsive
PostgreSQL port produced API 503 and a catalogue unavailable UI with
no fallback cards. Production build, strict TypeScript, ESLint, Ruff,
strict mypy, compilation, uv compatibility and whitespace checks passed.

The representative Hollywood/English/2025/multi-genre query returned
one title. On the small seeded database the measured plan involved
an index scan on titles and genre-index bitmap scans, with 1.410 ms
planning and 0.380 ms execution for the result query. The instrumented
filtered request uses three SQL statements regardless of page size.
This measurement does not establish production throughput.

Compose configuration validated. PostgreSQL ran in the existing local
Docker container. Full-stack image builds, Windows execution and CI for
this uncommitted milestone remain unverified. The cloud session has no
HTTP preview portal or authorized forwarding tool. Browser screenshots,
a 48-second recording, API JSON, network observations and the query plan
were saved outside the Git worktree.

At the final GitHub check PR #9 had merged at bab3e96 with its two
Application checks runs successful. The fetched main tree matched the
P1.3 parent used for P1.4. The P1.4 branch remained uncommitted.

### P1.4 final checkpoint

Verified main bab3e96 and merged PR #9. The phase-1.4 parent be5cadc
has the same tree. All six Phase 0 experiments, previous migration
files, and dependency locks match main. The review added API-side
artwork validation so an internal path in an artwork field becomes a
public placeholder, even when the API is consumed directly.

All 123 Python tests passed. A fresh disposable database exercised
publication scoping, seed idempotency, reference validation, relational
filters, pagination, ordered episodes and request-session cleanup.
The seeded 0002 → 0003 → 0002 → 0003 round trip preserved all
14 catalogue rows and three synthetic users. Alembic found no drift.

The production build, TypeScript, ESLint, Ruff, strict mypy, compilation,
lock validation and compatibility checks passed. Chromium catalogue and
auth workflows, including the database probe, passed. In a separate
outage test FastAPI returned 503 and the browser showed zero fallback
cards. Git excludes generated evidence and local database credentials.

npm audit and PyPI metadata reported zero known package advisories across
the reviewed frontend dependencies and 42 locked Python releases.
These checks exclude OS packages, bundled native code and container
images. Compose config validated. Full application container builds
and Windows execution remain unverified.

Phase 0 browser regressions and Node synchronization assertions passed.

## P1.5 hybrid MP4 playback · implemented and validated locally

Started from merged P1.4 PR #10 at `8966a61`. Added the media registry,
provenance, playback sessions, protected MP4 ranges and direct playback
from the opt-in synthetic loopback origin. Chromium played a Bollywood
movie, a Hollywood movie and episodes from the Web Series and TV catalogues.
The recording shows actual browser playback. Existing catalogue and
authentication flows remain functional. All 129 Python tests passed,
including 75 API tests against PostgreSQL and 54 Phase 0 tests.
See [delivery commands and measurements](MEDIA_DELIVERY.md) and
[ADR-022](DECISIONS.md#adr-022--p15-hybrid-progressive-delivery).

## P1.6 integrated HLS

Based on merged P1.5 PR #11 at `10bff58`. Integrated a single-rendition local
and remote HLS profile using existing sources, assets and sessions. Added
request-time authorization for local segments and renewal bounded by login
and source rights. Preserved MP4 and migrations through `0004_media_sources`.
See [reproduction commands](MEDIA_DELIVERY.md#p16-single-rendition-hls) and
[ADR-023](DECISIONS.md#adr-023--p16-integrated-single-rendition-hls).

The targeted PostgreSQL and API run passed 50 tests, including three new HLS
cases. Chromium verified local and remote HLS, retry after one interrupted
remote segment request, mobile episode playback, MP4 compatibility, isolation,
and controlled-clock renewal and expiry. Existing catalogue and authentication
browser workflows passed. The frontend production build, strict TypeScript,
ESLint, Ruff and strict mypy passed. Alembic reported no schema drift.
The recorded loopback run measured about 361 ms to local playback, 221 ms
to resume after seeking, 1,471 ms to remote playback with the injected
failure, and 386 ms to mobile episode playback. These are single-run lab
measurements. Linux was exercised and PowerShell commands were documented.

## P1.7 private viewing library

Based on merged P1.6 and its CI typing fix at `5f8a06f`. Added the
authenticated watchlist, viewing history with revision checks, resume,
start over, completion and next-episode navigation. Used authorized
synthetic fixtures in PostgreSQL and Chromium. See [ADR-024](DECISIONS.md#adr-024--p17-private-viewing-library).

Targeted PostgreSQL run passed 34 tests across viewing-library, MP4,
HLS and database suites. Chromium passed the library workflow, the
integrated HLS workflow including remote recovery and MP4 compatibility,
and the authentication workflow. CI-equivalent Ruff lint and format,
strict mypy, ESLint, TypeScript and the Next.js production build passed.
The disposable downgrade and re-upgrade retained prior catalogue, account
and media source rows. Schema drift checks passed. Full regressions remain
for the milestone checkpoint.

## P1.8 integration and v0.1.0 release candidate

Based on merged P1.7 PR #13 at `4fff6ce` with passing hosted checks.
Both locked application images built on Linux using verified build-only CA
trust. The Compose stack passed readiness, database outage and recovery,
backup and restore, media mount protection, and persistence across restart.
Migration `0005` and repeat seeding were verified inside the stack.
The MP4 test now handles the legitimate Start Over prompt and the profile
no longer describes the viewing library as a future feature.

The final local API run passed 81 Python tests. The unchanged 54 Phase 0
tests carry forward from P1.7. Ruff, strict mypy, ESLint, TypeScript and the
Next.js production build passed. Chromium exercised the Compose stack
including discovery, playback from all four local and remote MP4 and HLS
paths, session renewal, watchlist, history and account revocation.
npm audit and the PyPI advisory check reported no known vulnerabilities.
The OSV endpoint was unavailable. See the [release notes](RELEASE_NOTES_0.1.0.md)
and [ADR-025](DECISIONS.md#adr-025--phase-1-local-release-build-and-readiness).

## P2.1 ingestion and administration

P1.8 merged at `5848bcb` with hosted CI green. No v0.1.0 tag was present.
Added TMDB import and refresh, private administration and audit records,
bounded MP4 uploads, and protected S3-compatible MP4 ranges. Chromium
verified admin authorization, mocked import, publication, upload and
revocation. The local Moto S3 emulator verified object integrity and
authorized delivery. Live TMDB and external S3 verification remain open.

## P2.2 background media processing

Started from merged P2.1 at `68a9c97` with hosted CI green. Added
PostgreSQL job state, Redis Streams delivery, fenced workers and admin
job controls without changing the MP4/HLS playback contract. Nine targeted
tests passed using real PostgreSQL and Redis and the local S3 emulator.
Chromium passed upload, background validation, playback availability,
failure, retry and cancellation. Two workers shut down cleanly afterward.
Migration `0007` and schema drift, Ruff, strict mypy, ESLint, TypeScript
and the production build passed. Full regressions remain for the checkpoint.

## P2.3 private bitrate renditions

Based on merged P2.2 at `395e02e` with hosted checks green. Added private
MP4 renditions, attempt journaling, crash reconciliation, and admin
validation summaries. Fourteen targeted tests passed on real PostgreSQL,
Redis and FFmpeg, with Moto for S3. The four rendition tests passed again
after final storage durability changes. Migration `0008`, schema drift,
Ruff, mypy, ESLint, TypeScript and the production build passed. The
4.25-second synthetic 720p source produced three aligned renditions in
3.02 seconds and about 2.91 MiB, excluding the thumbnail. Peak subprocess
RSS for the final rendition suite was about 251 MiB.

The timing and memory figures describe the synthetic lab only. S3 verification
used Moto. A production S3 service and long-form workload remain unverified.
The private renditions have no HLS manifest or player switching in P2.3.

## P2.4 adaptive HLS

Started from merged P2.3 at `81a1117` with both hosted checks green.
Opted-in uploads now publish aligned private fMP4 HLS alongside their
validated MP4 renditions. Migration `0009_adaptive_playback` pins the ready
package to a playback session. The admin dashboard reports packaging
results and the player exposes verified adaptive quality and track choices.

Targeted PostgreSQL, Redis and FFmpeg validation covered rendition jobs,
protected HLS, library progress, cancellation and failed-output cleanup.
Sixteen distinct tests passed across the targeted runs. Migration
upgrade, downgrade, re-upgrade and schema drift checks passed. S3
delivery and cleanup used Moto. Strict mypy, Ruff, ESLint, TypeScript and
the Next.js production build passed.

For a 4.25-second synthetic specimen, the 360p, 480p and 720p variants
produced three aligned segments each and 2,842,376 HLS bytes. The full
worker job took 6.27 seconds. Chromium started a 40-second synthetic
specimen in about 1.15 seconds, manually switched from 720p to 480p,
returned to 720p in Auto and downshifted at 100,000 bytes/s. Playback
resumed after seeking in 5.45 seconds under that throttle. These are
single local observations. Native Safari, production S3 and the full
checkpoint suite remain unverified.

A follow-up Chromium run with English and Spanish AAC tracks and an
English caption verified alternate audio selection and loaded WebVTT
cues. It recorded 87 HLS responses, 0.76 seconds to start and 3.54
seconds to resume after the throttled seek.

Phase 2 release checkpoint passed the consolidated API suite with real
PostgreSQL, Redis and FFmpeg and Moto for S3 (95 passed). Chromium
authentication, MP4 and HLS resume, private viewing history, and
completion passed. The adaptive Chromium and production build evidence
above applies to the unchanged implementation. See the
[v0.2.0 release notes](RELEASE_NOTES_0.2.0.md) for upgrade and compatibility details.

## P3.1 private watch-party rooms

Based on merged P2.4 at `25acbd6`. Added migration `0010_watch_rooms`,
invitation-based membership and host closure, login-authenticated
WebSockets, and Redis Pub/Sub presence separate from processing jobs.
The web app supports creating and joining rooms and displays connection
and participant state. Playback stays independent.

The room and database validation passed 28 tests with PostgreSQL and Redis,
including two API instances, expiry and logout, disconnection, room isolation,
publication checks, frame limits, and Alembic migration and drift checks.
Chromium verified desktop and mobile creation, joining, reconnecting, leaving
and closing. Ruff, strict mypy, ESLint, TypeScript, the production frontend
build and Compose configuration validation passed. Hosted CI, production WSS
termination and the full suite remain for the checkpoint.
Eight additional media-worker and HLS playback regression tests passed.

P3.1 checkpoint: 101 API tests passed using PostgreSQL, Redis, FFmpeg
and Moto. Room and worker regressions used separate Redis logical
databases and distinct names. Hosted CI now runs the room tests using
the same separation. The desktop/mobile Chromium and build evidence
above applies to the unchanged application code.

## P3.2 synchronized watch-party playback

Based on merged P3.1 at `94cbdf2` with both hosted checks green. Migration
`0011_room_playback` persists the timestamped room timeline. Host commands
use an expected sequence and PostgreSQL row locking. Room players
bootstrap from snapshots, estimate server time and correct drift without
sending local media events back as commands.

Seven targeted room tests and nine MP4/HLS regressions passed with real
PostgreSQL and Redis as applicable. Alembic migration and drift checks,
Ruff, strict mypy, ESLint, TypeScript and the production build passed.
Two Chromium processes on two API instances verified delayed-state
handling, play/pause, seeking and reconnect bootstrap. Six samples after
the seek produced median/max drift of 11/11 ms for HLS and 17/17 ms for
MP4, with paused gaps of 28 and 4 ms respectively. These are local
single-run measurements. Production latency, Safari and impaired-network
buffering remain unverified.

The P3.2 checkpoint reused those results and added a two-instance adaptive
HLS run with independent 720p and 360p selections, alternate audio and
subtitles. Six post-seek samples measured 2 ms median and 5 ms maximum
drift, with a 26 ms paused gap. This loopback result does not establish
production accuracy. Consolidated Phase 3 regressions remain for P3.4.

## P3.3 watch-party collaboration

Started from merged P3.2 at `cde65dc` with both hosted checks green.
Migration `0012_room_collaboration` adds expiring and revocable invitations,
membership removal, bounded chat history, mute/block and host report review.
Redis invalidates chat history across API instances without publishing
message bodies. The UI renders all chat as text.

Ten distinct targeted PostgreSQL/Redis room tests passed, including the
migration cycle and schema drift checks in their fixture. Desktop and
mobile Chromium sessions across two API instances passed live chat, text
rendering, reporting, moderation, mute and removal. The P3.2 synchronized
HLS/MP4 workflow also passed across both instances. Ruff, strict mypy,
ESLint, TypeScript and the frontend production build passed. Physical
cleanup of expired chat in idle or closed rooms requires the documented
maintenance command. Full regressions are reserved for P3.4.

P3.3 checkpoint verified chat delivery during synchronized play and seek
in two Chromium processes connected to separate API instances. Median
post-seek drift was 7 ms for HLS and 22 ms for MP4 in this loopback run.
The migration rollback check verified that revoked or expired invitation
codes remain unusable under the older schema, then passed re-upgrade
and schema drift checks. The unchanged application reuses the prior room
tests and frontend build evidence. Idle-room data deletion still requires
the maintenance command, and review remains local to the room host.

## P3.4 room recovery and reliability

Started from merged P3.3 at `2f76b80`, with both hosted checks green.
Added authenticated reconnect, versioned snapshot refresh, retry-safe media
revalidation, expired-room cleanup and anonymous synchronization telemetry.

Twelve targeted PostgreSQL/Redis tests passed, including an authenticated
WSS upgrade and foreign-Origin rejection through a loopback TLS relay
with certificate verification. Ruff, strict mypy, ESLint, TypeScript and
the production build passed. Two Chromium clients across two API instances
recovered after network loss, a host API restart and a Redis restart.
Elapsed time from restoration to resumed playback was 320 ms, 1,710 ms
and 413 ms, respectively. The post-recovery playback gap was 6 ms in one
pair of HLS samples. The independent delayed-event and concurrent-chat
regressions passed with median post-seek drift of 9 ms for HLS and 22 ms
for MP4. These are loopback measurements. Production WSS, Safari and
long-haul network behavior remain unverified.

## Phase 3 release checkpoint

The consolidated suite passed 107 API tests with PostgreSQL, Redis,
FFmpeg and Moto, including migration upgrade/downgrade and schema drift,
authentication, private room and chat controls, real-time recovery, and
worker regressions. Docker Compose built the API, web and worker images,
migrated and seeded PostgreSQL, and reached readiness both at startup and
after an API/Redis restart. Reused passing lint, type and Chromium
recovery evidence for unchanged application code. The checkpoint's
adaptive HLS Chromium run used independent 720p and 360p selections and
measured 10 ms median and 11 ms maximum post-seek drift on loopback.

npm audit found zero production advisories. PyPI metadata returned no
active advisories for 33 resolved Python runtime releases. Those checks
exclude container OS packages and bundled binaries. Credential-pattern
and Git artifact checks passed. See the
[v0.3.0 release notes](RELEASE_NOTES_0.3.0.md) for remaining limitations.

## P4.1 live ingestion and channel management

Based on merged P3.4 at `8483126` with both hosted checks green. Migration
`0013_live_channels` adds channel and broadcast state. The live Compose
service validates one-time RTMP publisher keys in PostgreSQL and supervises
one bounded FFmpeg encoder. Live TV discovers published channels and uses
session-authorized HLS.

Four targeted PostgreSQL tests passed, covering live authorization and
state transitions plus existing HLS playback. Alembic migration and drift
checks, Ruff, strict mypy, ESLint, TypeScript and production builds passed.
The Compose lab started the API, PostgreSQL, web and live encoder.
Chromium played synthetic HLS 11.25 seconds after publisher launch,
including discovery polling and initial buffering. The lab rejected an
invalid RTMP key, denied anonymous HLS, and confirmed revocation blocked
new media requests, stopped the publisher and removed generated output.

The initial live relay configuration needed RTMP access logging disabled
to run without write permission to system logs. The corrected configuration
passed the loopback run. Production RTMPS, external publishers, live
adaptive bitrates and horizontal ingest scale remain unverified.

P4.1 checkpoint passed seven additional VOD tests covering MP4 delivery,
authorization, source selection and the adaptive HLS ladder. It reused
the passing live RTMP/Chromium, single-rendition HLS, migration, Compose
and code-quality evidence for unchanged application files. Consolidated
Phase 4 regressions remain for P4.3.

## P4.2 rolling and adaptive live HLS

Started from merged P4.1 at `674af15` with both hosted checks green.
Live packaging validates media sequences and program timestamps. The
optional 240p/360p ladder uses aligned two-second segments. One retry is
allowed before the first publication. An interrupted published timeline
ends and requires a new broadcast.

Five targeted PostgreSQL/HLS tests passed. Ruff, strict mypy, ESLint,
TypeScript and the production build passed. Synthetic FFmpeg checks kept
nine segments in single-rendition mode and 18 total in adaptive mode.
Compose integration used the existing P4.1 API and live images with the
updated modules mounted. Two Chromium viewers played the adaptive stream,
refreshed rolling playlists, switched down to 240p under bandwidth
throttling, recovered a viewer disconnect, and verified protected
variants and segments, publisher interruption and output cleanup.

The final loopback run measured 8.34 seconds from publisher launch to
playback, approximately 6.32 seconds from publisher to playhead, and
1.14 seconds to resume after viewer connectivity returned. The latency
estimate subtracts the playhead from elapsed publisher time. The media
sequence advanced from 0 to 4 during the measured check. Production
latency and Safari remain unverified.

### P4.2 resource and compatibility checkpoint

Seven additional PostgreSQL tests passed for authorized VOD MP4 and
adaptive HLS delivery. The unchanged rolling live tests, including
publisher interruption and authenticated segment requests, apply to this
candidate.

A separate unpaced 24-second synthetic FFmpeg specimen measured these
retained MPEG-TS bytes and encoder process resources on the Linux lab:

| Profile | Segments | Retained bytes | CPU seconds | Peak RSS |
| --- | ---: | ---: | ---: | ---: |
| 360p | 9 | 2,017,804 | 2.02 | 117,232 KiB |
| 240p + 360p | 18 | 3,043,156 | 3.32 | 117,244 KiB |

These samples exclude the relay, container overhead and viewer traffic.
They do not establish production resource needs. The loopback latency
and recovery figures above apply to the synthetic real-time browser run.
A restarted publisher requires a new broadcast and key.

The live-edge checkpoint verified that Go live advanced a deliberately
rewound viewer and resumed within 6.5 seconds of the seekable end. It also
repeated publisher interruption, denied unauthenticated variant and segment
requests, and verified output cleanup. Startup was 8.34 seconds,
estimated publisher-to-playhead latency was 6.33 seconds, and viewer
network recovery was 580 ms. Fresh relay trials encountered an intermittent
first-publish encoder failure before any HLS became available. The measured
run succeeded with a new broadcast and key. The cause remains unverified.

## P4.3 Electronic program guide, DVR and replay

Added timezone-aware schedules, a bounded live seek window and private
replay approval through the VOD worker. PostgreSQL, Redis and FFmpeg
integration validated archive capture, job execution, authorized MP4 range
delivery and denial after rights expiry. Existing targeted live and HLS tests
passed. The Chromium guide showed the active program. In the disposable
Compose lab the RTMP broadcast stayed scheduled, blocking end-to-end DVR,
interruption recovery and browser replay verification. No new live latency
or resource measurements were recorded.

### Phase 4 release checkpoint

The release candidate is based on merged P4.2 at `7be3922`. Compose
started healthy PostgreSQL, Redis and API services with the live and
processing workers. The API container used the candidate source mounted
over the existing image. Alembic upgrade, seed and drift checks passed.
Chromium passed authentication and showed the current live program.
RTMP publication again left the broadcast scheduled. DVR, broadcast
restart and replay remain unverified end to end in Chromium.

The npm production audit reported zero advisories. The Python audit
could not complete because PyPI returned HTTP 503 for jmespath metadata.
Generated live segments and staging files are ignored under the private
local media directory. The [v0.4.0 notes](RELEASE_NOTES_0.4.0.md) carry
forward the earlier P4.2 loopback measurements and their limits.

### Phase 4 RTMP stabilization

On merged main at `955c25f`, the standalone live worker received the
publisher callback but SQLAlchemy could not resolve the broadcast's replay
job foreign key during flush. The callback had prepared HTTP 204 before
commit, so nginx admitted the publisher although the claim rolled back.
Load the worker's dependent models explicitly and acknowledge publication
only after the transaction commits. A callback regression asserts HTTP 403
on commit failure.

The five affected live API tests passed with PostgreSQL and Redis.
Ruff and strict mypy passed. A fresh `pip-audit` run against the locked
production dependency export reported no known vulnerabilities.

A separate startup trace found FFmpeg sometimes probed an audio-only
input before video arrived. The relay now waits for a video keyframe.
FFmpeg uses a bounded two-second probe and can retry twice within the
existing startup deadline. The loopback Chromium workflow uses the
published RTMP port and a disposable seeded catalogue. It verifies
the replay's exact source against the resulting playback session.

Ran `STREAMX_WEB_URL=http://127.0.0.1:13066 apps/api/.venv/bin/python apps/web/tests/live_dvr_browser.py`
against the isolated Compose lab. Chromium passed RTMP publication,
live HLS, pause/rewind/resume, return-to-live, expired segment rejection,
admin interruption, replacement playback and abrupt publisher loss.
The replay job succeeded and Chromium played that exact source. The
replacement reached playback in 8.18 seconds. This is loopback startup,
not production latency. Production RTMPS, remote network recovery and
Safari were outside this checkpoint.
