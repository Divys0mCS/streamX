# Architectural decision records (initial proposals)

| ID | Decision | Rationale / trade-off |
|---|---|---|
| ADR-001 | Modular monolith FastAPI first | Lower local complexity; split only with measured need. |
| ADR-002 | HTTP media + WebSocket control | ABR and CDN compatibility; room commands independent of bytes. |
| ADR-003 | PostgreSQL metadata, filesystem/object storage media | Avoid database blobs; lifecycle management across stores required. |
| ADR-004 | Local-first, synthetic fixtures | Low cost, safe rights, reproducible; not production parity. |
| ADR-005 | Same-origin cookie sessions for P1 | Browser-compatible protected media requests; CSRF and session lifecycle needed. |
| ADR-006 | Single HLS rendition first, ABR automation P2 | Separate delivery learning from worker orchestration. |
| ADR-007 | Redis introduced when needed | No unnecessary service in P1; P2 durable jobs and P3 transient pub/sub are different responsibilities. |
| ADR-008 | Private rooms, authoritative playback state | Consistency and privacy; clock drift and recovery must be handled. |
| ADR-009 | Live broadcast HTTP by default, WebRTC optional | Scale/latency trade-off; no SFU until interactive requirement. |
| ADR-010 | Baseline security from first feature | Phase 6 hardens, not first introduction of security. |
| ADR-011 | Incremental implementation and milestone gates | Learn and verify each subsystem; slower initial breadth, less debugging ambiguity. |
| ADR-012 | No paid infrastructure or deployment by default | Avoid unexpected costs and public exposure; user approves changes. |

These are proposed baseline choices from the architecture discussion. For changes, append ADR with date, status, context, alternatives, decision, consequences, testing/migration and approval if consequential. Do not overwrite decision history. Unknowns: final brand, exact runtime versions, production concurrency, region, budget, licensing terms, CDN/DRM vendors, retention and SLOs; resolve only when needed. 

## ADR-013 · 2026-12-15 · Accepted for P0.2 only

Use one lossless x264 video reference and one AAC encode for the synthetic lab.
A lossy reference could introduce artifacts before comparison. Re-encoding
audio or chaining resized outputs would add variables. Encode every variant
from the reference, copy AAC, fix the GOP and preset, and vary one setting
per comparison. The reference costs more space and some players may lack
lossless H.264 support. Validate with FFprobe and full FFmpeg decoding.
These settings apply only to the experiment. No platform migration or
production encoding policy follows from this choice.

## ADR-014 · 2026-12-15 · Accepted for P0.3

Use a single static MPEG-TS VOD playlist and a native-first HTML video player
with locally pinned HLS.js 1.6.13 (Apache-2.0) for Media Source Extensions.
This exposes individual HTTP objects without CDN, live or multi-rendition
complexity. Reuse P0.2's synthetic sources, closed-interval keyframe settings,
bounded subprocess pattern and per-frame inspection approach. Its six-second
MP4-specific validator, MOV demuxer and AAC stream copy do not fit independently
decoded TS files, so the lab has its own local runner and validation rules.
Use a strict generated playlist profile and fixed HTTP routes. This trades
general playlist compatibility for explicit reference validation. Verify by
independent decoding, HTTP tests and Chromium playback through both paths.
No migrations or production packaging decisions.

## ADR-015 · 2026-12-15 · P0.4 local WebSocket lab

Use one loopback FastAPI/Uvicorn process and in-memory membership. Give each
peer a bounded FIFO and its own writer so a slow send cannot delay fan-out.
Disconnect congested peers instead of retaining an unlimited backlog.
Use correlated application heartbeat events to detect a stalled client
event loop. Reconnect with jitter and assign a new connection ID. Messages
can be missed during outages. This educational /ws protocol stays separate
from proposed authenticated room APIs and HTTP media. No data migration.
Validate with real loopback clients, controlled queue tests and two Chromium
contexts. No production protocol or infrastructure change.

ADR-015 implementation detail: use strict Pydantic schemas for incoming
events. Measure an application's round trip on one browser clock by matching
the sender and request ID of the broadcast echo. This adds no protocol event,
requires no clock synchronization and makes no delivery claim about peers.

## ADR-016 · 2026-12-15 · P0.5 local watch party

Use a single asyncio process to serialize host commands without awaiting
network I/O inside the transition. Store an anchored timeline, revision
and original host per room. Broadcast snapshots through separate bounded
writers. The alternative of forwarding arbitrary player actions would
permit competing clocks and control feedback. Clients sample server time
and correct their own HLS player without pausing others.

A lost host pauses the room and reserves the role for 15 seconds after
detection. A temporary per-seat credential permits only the same session
to return. Explicit host departure or expiry closes the room. This favors
predictable authorization over automatic host election. Reload loses the
in-memory credential. Restart loses every room. No persistent migration,
production entitlement or distributed consistency claim. Verify with
deterministic clock tests, real sockets and independent browser contexts.

## ADR-017 · 2026-12-16 · P0.6 single-publisher RTMP on loopback

Use two local FFmpeg processes. The synthetic publisher encodes H.264 and
AAC once. The receiver listens for one RTMP connection on a verified IPv4
loopback port and remuxes to ordinary MPEG-TS HLS. A separate media server
would add installation and lifecycle costs without a requirement for
multi-publisher routing. The protocol boundary remains independently
observable. FastAPI handles fixed local controls and HTTP asset delivery.

Publish six complete two-second segments with three retained beyond the
playlist. Withdraw the feed on failure or Stop. Restart creates a new
session namespace and timeline, avoiding cross-session cache reuse.
Viewers reattach automatically after operator restart. Keep HLS.js as the
instrumented default. Native HLS can hide timing or seekable ranges.

This single-process supervisor relies on trusted localhost access and
normal OS shutdown. Phase 4 still needs authenticated ingest, protected
delivery, channel ownership, recovery policies and an end-to-end latency
budget before choosing LL-HLS or another transport.

## ADR-018 · P1.1 application foundation

Next.js App Router provides the catalogue shell and URL-driven fixture
queries. A server-only typed API client handles operational health.
FastAPI is the application boundary, starting with bounded local
settings, request IDs and versioned operational endpoints. Keep fixture
search independent from that client so P1.4 can replace the data source.
Apply genre OR and cross-category AND after the route scope. Keep industry,
country, original language and available audio as separate fields.

## ADR-019 · P1.2 PostgreSQL catalogue

Use SQLAlchemy 2 and synchronous Psycopg sessions with bounded pools.
Alembic owns schema changes. A single typed title table holds industry
and original language as independent foreign keys. Separate declared
language associations from media asset tracks. Validate movie and
episodic ownership with composite foreign keys and an exclusive
playable check. Use stable UUIDv5 mappings to refresh the fictional seed
transactionally. Tests run on a distinct, empty PostgreSQL database
with an explicit _test suffix. Health checks retain application
liveness independent of database readiness.

## ADR-020 · P1.3 account and session boundary

Use Argon2id to hash passwords and store digests of random session
credentials in PostgreSQL. Keep credentials in HttpOnly cookies.
A same-origin Next.js proxy forwards allowlisted operations. Require
origin validation and CSRF tokens before state changes, including login.
Server-side roles remain independent of browser presentation. Role
changes revoke credentials, requiring fresh authentication.

## ADR-021 · P1.4 PostgreSQL catalogue boundary

Use one anonymous catalogue service with explicit publication scope.
Keep SQL construction in the repository and serialize a public
projection without internal media data. Genre matching uses EXISTS
and OR across values, and intersects other categories. Use literal
case-insensitive substring search with bound patterns, bounded offset
pagination and stable ordering. Defer search-specific indexes until
the data and workload justify them. Next.js reads the catalogue API
server-side with no persistent caching and an explicit outage state.

## ADR-022 · P1.5 hybrid progressive delivery

Keep catalogue metadata, playable ownership, physical assets and approved
sources distinct. Require explicit provenance before enabling a source.
Bind each protected playback session to a login, its owner and one
playable-owned source. Deliver local MP4 through authenticated bounded range
reads. Allow remote MP4 through the opted-in independent loopback provider
for the synthetic demonstration. Store official destinations as separate
outbound navigation. Reserve HLS and embedded sources until their delivery
and provider policy can be implemented and verified.

## ADR-023 · P1.6 integrated single-rendition HLS

Package H.264/AAC VOD into MPEG-TS with a fixed closed GOP and an allowlisted
playlist format. Reuse the existing media source types and asset ownership.
HLS derivation records the parent source and the package profile in the
registry fingerprint. Both source and parent must remain authorized.
Keep local manifests and segments inside the playback-session boundary.
Renew the same session in place after authentication and CSRF validation
to keep relative HLS URLs stable. Preserve native MP4 and prefer native
HLS with HLS.js as the browser fallback. The synthetic remote origin
remains opt-in and credentialless.

## ADR-024 · P1.7 private viewing library

Save watchlist entries by user and title and viewing progress by user and
playable. Progress writes require a current playback session and verified
duration. A client compares its last observed revision and supplies a
distinct write ID. Writes and deletes serialize on the owning user row.
Deleting a history entry replaces its revision and clears its viewing
values. The hidden marker prevents a delayed update from restoring history.
The native media element supplies playback events for MP4 and HLS. A stale
player must be reopened before it can write again.

## ADR-025 · Phase 1 local release build and readiness

Use locked builds with the system certificate store. Allow an operator to
supply a verified CA bundle as an optional build secret for restricted
networks. Keep the bundle out of the final images. Build contexts contain
only application inputs and the runtime processes remain non-root.
Start the web service after the API confirms the expected database revision.
Persist the database in a Compose volume and mount the host-operated media
store read-only. Keep database host access opt-in and loopback-only for
native registration tools.

## ADR-026 · Private metadata and media ingestion

Keep metadata import, publication and playback authorization independent.
Require explicit industry classification, stable TMDB IDs and provenance
attestation. Reuse the authenticated media API for S3 ranges instead of
issuing public URLs. Use local temporary staging, isolate the packaged
prefix, and log successful changes with their administrative actor.

## ADR-027 · PostgreSQL-backed Redis Streams processing

Treat the PostgreSQL job row as the dispatch outbox and the execution
authority. A worker reconciles undispatched rows and expired leases, sends
only job IDs through Redis Streams, and acknowledges messages after the
database outcome. Source registration and job completion commit together
under a lease check. Expired or cancelled workers cannot publish.
Validated output remains MP4. Dead jobs retain their inputs for explicit
retry or discard.

## ADR-028 · Private aligned rendition sets

Keep rendition generation opt-in per upload. Encode bounded H.264/AAC MP4
profiles at 24 fps with closed two-second GOPs and aligned timestamps.
Reserve an attempt namespace in PostgreSQL before creating any output.
Only expose its validation summary after the source and job commit with
a current lease. Sweep abandoned attempt namespaces after their grace
period. Playback continues to reference the existing source.

## ADR-029 · Publish adaptive HLS with the rendition attempt

Remux validated aligned MP4 renditions to fragmented MP4 HLS within their
existing attempt journal. Store every object privately and commit package
readiness with the source and job under the current lease. Cleanup covers
abandoned local directories and S3 prefixes. Bind each new adaptive
playback session to one ready rendition set in migration 0009. Keep
playlist references relative so the existing same-origin session boundary
applies to every dependency and renewal retains the current media timeline.
Existing rendition sets are packaged when the authorized source specimen
is submitted again with transcoding enabled. Native HLS controls are
browser-dependent. Existing remote MP4 and single-rendition HLS remain
provider-direct.

## ADR-030 · Authoritative private rooms with transient presence

Use PostgreSQL for membership and a distinct Redis Pub/Sub namespace
for cross-instance invalidation. Recheck database authorization on
snapshots and on a short timer. Track each connection separately so
closing one tab preserves any other live connection from that user.
Use opaque, high-entropy invitation codes and persist only their hashes.
Keep playback on its existing HTTP authorization path.

## ADR-031 · Sequence-fenced room playback

Persist the room timeline in PostgreSQL with an anchor position, timestamp,
playing flag and sequence. Serialize host commands against the expected
sequence under the room row lock. Broadcast invalidations through the
existing room channel after commit. Members receive snapshots and can
bootstrap from the same timeline on another API instance. The browser
estimates the server clock over the room socket and seeks when local drift
exceeds the configured tolerance. Explicit host buttons are the only source
of room commands. Local player events and media requests stay independent.

## ADR-032 · Invitation rotation and member-filtered room chat

Keep one rotating invitation per room with a short expiry. Preserve
removal state until the host restores invitation eligibility. Bind a socket
to its original membership so an old connection cannot resume after a new
join. Persist bounded room chat and reports in PostgreSQL. Publish only an
invalidation through Redis and query history with the current viewer's
permissions and preferences. Render message text without HTML interpretation.

## ADR-033 · Reconnect from snapshots

Recover transient room disconnects with capped, jittered backoff and a
fresh authenticated socket. Pause the local room player during the gap and
resume from a complete snapshot once the clock is calibrated. Never replay
pending chat or playback commands. A connection-local delivery number lets
clients discard duplicate and out-of-order snapshots. A sequence gap is
repaired by the next complete snapshot, and heartbeat refresh protects
against a missed final update. Keep the last committed timeline running
when the host disconnects. Host authority remains with the original host.

## ADR-034 · Authorized RTMP relay and single live encoder

Reuse Phase 0.6's short HLS segments and bounded sliding window. Put RTMP
publication behind a synchronous nginx-rtmp authorization callback.
A PostgreSQL row lock consumes a high-entropy, expiring credential on
its first successful publish. Keep the relay callbacks and control
socket inside the encoder service. The encoder pulls the accepted
broadcast over loopback with its own ephemeral credential and writes
private HLS. Public metadata is separate from session-authorized media.
P4.1 runs one local encoder slot and does not package adaptive live
renditions.

## ADR-035 · Bounded live HLS windows

Keep live HLS on the existing protected HTTP delivery path. Use atomic
rolling playlists, program date-time and independently decodable
two-second segments. Provide an opt-in 240p/360p ladder from one FFmpeg
process with a shared video cadence. Keep the single 360p profile as the
resource-constrained default. An encoder interruption ends its timeline.
A new authorized broadcast uses a new URL and sequence namespace, keeping
timestamps and segment identities separate across interruptions. HLS.js
controls adaptive selection and the live edge. Native HLS remains a fallback.

## ADR-036 · Reuse live HLS for DVR and VOD ingestion for replay

Keep guide schedules separate from broadcast state. Bound DVR by both time
and disk budget. Produce private excerpts only for explicitly opted-in
broadcasts that reach live status and end cleanly. Require separate replay
approval and expiring rights before handing the excerpt to the existing
VOD validation worker. This keeps replay authorization independent of
permission to transmit live and keeps rejected media out of public storage.
