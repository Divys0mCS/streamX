# Phase 0 final technical and release readiness review

The six local experiments demonstrate a complete learning path from
HTTP byte ranges to live broadcasting. GitHub reports PRs #1–#5 merged.
Fetched main at `6bf8886` contains all five original implementation
commits. Its experiment trees match the previous working base at
`3632c04`. The P0.6 branch was fast-forwarded to that fetched main.
The consolidated checkpoint requires review and validation on merged
main before tagging `v0.0.6`.

## Validated architecture and measurement examples

| Lab | Objective and measured evidence | Reusable pattern |
|---|---|---|
| P0.1 | Progressive MP4 with 206 responses and forward/back seeking to 7 s and 2 s | Byte-range fixtures and independent media origin |
| P0.2 | Compare actual FFmpeg encodes. Prior 720p CRF 18 and 30 outputs were 2,152,091 and 448,106 bytes | FFprobe validation and safe argv construction |
| P0.3 | Single-rendition VOD HLS with keyframe-aligned segments and controlled missing-media failure | Relative media paths, manifest validation and HLS.js playback |
| P0.4 | FastAPI WebSockets with heartbeat, echo and reconnect | Bounded queues, strict event schemas and cleanup |
| P0.5 | Authoritative room state and independent HLS delivery. Checkpoint maximum settled local error was 98.59 ms | Revision ordering, snapshots and threshold-based correction |
| P0.6 | H.264/AAC through actual loopback RTMP, six-slot TS HLS and independent viewers | Session namespaces, atomic publication, retention and FFmpeg lifecycle checks |

The application API, media delivery and real-time control serve separate
purposes. WebSocket timing measures the control path. Live HLS includes
encoding, segment accumulation and browser buffering. The P0.6 estimated
source-to-presentation delay uses frame timing and a browser presentation
callback. Live-edge distance uses playlist timeline minus currentTime.
They measure different intervals. Neither establishes physical display latency.

## Consolidated checks

| Check | Result |
|---|---|
| Python unittest per lab | 7 + 9 + 6 + 14 + 12 + 6 passed |
| Node synchronization assertions | Passed |
| Chromium P0.1, P0.3, P0.4, P0.5 and P0.6 | Passed |
| Ruff lint and formatting | Passed across 31 Python files |
| Strict mypy | Passed across 31 Python files, with documented untyped psutil imports |
| Python compilation, Node syntax, pip check and Git whitespace | Passed |

P0.1 used its existing browser script against an ephemeral loopback port.
P0.6 independently decoded seven consecutive segments with 48 frames each
and first keyframe PTS from 1.421 to 13.421 s in two-second steps. Its
browser test verified two established RTMP endpoints, late admission,
independent buffering, Go Live, publisher failure, session replacement
and reattachment. The integration test observed retention at sequence 1
and HTTP 410 at sequence 4. Normal shutdown reaped the children.

## Dependency and security review

Installed Python versions matched the applicable pins. PyPI release
metadata returned no active advisories across the 19 unique pinned
versions, including Windows-only Colorama. Official npm audit reported
zero vulnerabilities for each of the three locked HLS.js 1.6.13 installs.
All three lockfile entries agree on version, registry and SHA-512.
HLS.js and Playwright use Apache-2.0. psutil, Uvicorn and Starlette use
BSD-3-Clause. FastAPI uses MIT. See the lab guides for transitive licenses
and FFmpeg/Chromium notices. These checks cover published package records
and compatibility, with OS and binary advisories outside their scope.

All lab services bind to loopback by default. P0.6 fixed argv and destination,
host and origin checks, bounded diagnostics and segment retention fit a
trusted local machine. FFmpeg writes temporary files before rename.
Session directories prevent stale cache collisions. The supervisor waits
for a verified listener and cleans up both processes after stop or failure.
The watch-party credentials remain in memory, with stored digests and
redacted inspector output. Git ignore checks and a targeted tracked-file
secret scan found no generated artifacts or matching secret material.
This scan is limited to common key and token forms.

Native Chromium HLS played with the startup window adjustment but supplied
no seekable edge. HLS.js provides the instrumented path. Windows, Safari
and WAN performance remain unverified. A local process can reach the
loopback lab. Hard-killing the supervisor may leave workers or files.
The FFmpeg receiver is a single trusted publisher listener. Hosted ingest
needs authentication, isolation, quotas and independent process containment.
The local HTTP origin lacks entitlement checks. The WebSocket labs lack
durable identity, membership and multi-instance state. Keep their patterns
and fixtures as references when those components are redesigned.

## Phase 1 architecture review

Proceed after explicit Phase 1 approval and verification of the merged
Phase 0 checkpoint. P1.1 is the first recommended milestone. Adopt the
documented modular monolith with Next.js/React/TypeScript and Tailwind,
FastAPI/Pydantic/Uvicorn, PostgreSQL, SQLAlchemy 2 and Alembic. Pin runtime
and package versions and lock dependencies. Compose and a same-origin
local reverse proxy belong in the environment design. A maintained
Argon2id implementation arrives with identity in P1.3.

Suggested layout uses `apps/web/`, `apps/api/` with identity, catalogue,
media, playback, library and admin modules as authorized, `infra/local/`
for Compose and proxy configuration, and `tests/e2e/` for integration.
Keep `experiments/` runnable independently.

| Milestone | Acceptance review |
|---|---|
| P1.1 | Local Compose boot from documented environment, separate liveness/readiness, pinned builds, clean shutdown and a smoke test |
| P1.2 | Empty database migration, idempotent seed and constraints on playable and active asset associations |
| P1.3 | Registration, login, revocation, role and CSRF tests with no sensitive values in logs |
| P1.4 | Published-only browse/detail with pagination and admin write authorization |
| P1.5 | Authorized Range access with expiry and denial for unrelated sessions |
| P1.6 | Verify protection on both manifest and each child segment, plus playback and error states |
| P1.7–P1.8 | Revision-aware progress, watchlist, keyboard access and full local end-to-end demonstration |

Decisions to record include runtime and lockfile policy, local proxy routes,
readiness semantics, migration/seed ownership, cookie and CSRF settings,
media authorization on every request, and progress conflict handling.
The schema already distinguishes titles, playables and asset versions.
Keep readiness dependent on usable dependencies without exposing internals.
Reuse the lab fixtures and measurements to exercise services. Introduce
production data and distributed components only under their respective gates.

## Final browser observations

Both RTMP TCP endpoints were established on 127.0.0.1, between ports
42586 and 42121. Captured playlist sequences advanced 0 → 1 → 5.
Each viewer received 14 successful playlists and 16 segments including
repeats. While viewer B's segment request was held, A advanced from
10.94 s to 16.90 s. Go Live left 3.12 s to the edge. Native Chromium
also played at 390 px wide after waiting for three segments.

| P0.6 timing | Samples | Min | Median | Max |
|---|---:|---:|---:|---:|
| Viewer A edge gap | 8 | 3.053 s | 3.573 s | 4.096 s |
| Estimated source to presentation | 8 | 4.448 s | 4.509 s | 4.515 s |

Thread scheduling and frame timestamp approximation affect the
estimates. The P0.5 regression peaked at 99.73 ms in settled windows
relative to each tab's own timeline estimate.

The file-count safeguard stops the feed if more than 12 TS files
are observed. FFmpeg deletes segments independently of the HTTP origin,
so an expiry exactly during a file read can race with the response.
A production origin should give readers stable access for the lifetime
of each response and handle eviction and contention explicitly.

## Five-minute repeat on the final implementation

Ran live_app.py and endurance_test.py with the file-count safeguard
and native startup adjustment present. The sustained viewer used HLS.js.
The separate native-browser check exercised its startup adjustment.

| Metric | Observed |
|---|---:|
| Uptime | 300.98 s |
| Complete segments at final sample | 149 |
| Media sequence | 0 → 143 |
| Final retained segments | 9 |
| Sampled peak and final storage | 2,396,666 and 2,367,721 bytes |
| Median combined FFmpeg CPU and RSS | 9.9% of one core and 85.41 MiB |
| Sustained edge gap after 10 s | 2.302–5.033 s, median 3.864 s |
| Post-start waits and player retries | One 1.86 s wait, zero retries |

The final sample preceded the next complete segment. Other regression
checks ran concurrently. Compared with the earlier trial, the edge gap
was higher and the startup wait slightly longer. Both runs recovered
from the early wait and settled at nine retained segments. Normal
shutdown removed the workers. The report.py output also records encoder
pipe intervals, segment publication approximations and playlist snapshots.
