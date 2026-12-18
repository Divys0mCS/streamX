# System architecture

## End-state (conceptual)
```
Browser / future mobile + TV                 Admin / authorized broadcaster
   | HTTPS REST   | WSS           | HTTPS media       | uploads / RTMP / SRT
   v              v               v                   v
API gateway    WS gateway      CDN / edge          Raw asset storage / live ingest
   |              |               |                   |
FastAPI app    Room service       |                 Durable job queue / live encoder
   |              |               |                   |
PostgreSQL     Redis room state   |                 FFmpeg workers / live packager
   |           + pub/sub          |                   |
   |              |               +<-------------- Packaged origin / live origin
   +--------------+ metadata/events                  HLS/DASH manifests + segments
                    Observability, security, CI/CD, backups across all planes
```
The client requests authorization from the API, then retrieves media from the media origin/edge directly. The API does not proxy video bytes in the production design. A local experiment may use a small dedicated HTTP server. Distinguish a control message from video data. The CDN and distributed components are future additions, not Phase 1 dependencies.

## Planes
- Application plane: HTTPS REST, authentication, catalogue, entitlement, watch progress, admin and EPG metadata.
- Media plane: source ingest, processing, packaging, storage, HTTP Range or HLS/DASH delivery. Live path uses RTMP/SRT ingest and LL-HLS delivery; WebRTC only for optional interactive cases.
- Real-time control plane: authenticated WebSocket connections, authoritative room state, ordered events, presence, chat and reconnection; each viewer obtains media independently via HTTP.
- Operations plane: metrics/logs/traces, audit, secrets, migrations, backups, CI/CD and recovery. Apply baseline security from Phase 0/1.

## P0: learning lab
Separate localhost experiments with generated fixtures, no user database or public access. HTTP progressive playback -> FFmpeg -> HLS -> WebSocket -> synchronized playback -> optional local live ingest. Lessons, observed network behavior, troubleshooting, reproducible commands and tests. No public streams.

## P1: VOD
Next.js frontend + FastAPI modular monolith + PostgreSQL. Modules: identity, catalogue, media registry, playback authorization, library/progress, admin. Dedicated Nginx/media service serves private local volume via authorized requests. A local dev reverse proxy routes `/api`, `/media`, and app under one origin; API may use internal redirect to media server rather than streaming bytes. Protect manifests, segments and direct MP4; no raw volume public mount. Admin registers manually prepared media. Single HLS rendition and optional progressive MP4 are sufficient. For cross-origin deployment later, document explicit allowed origins and credentials. No Redis requirement or auto transcoding.

VOD flow: title lookup -> playback request -> validate entitlement -> return session and media manifest path -> browser fetches manifest and segments via authorized path -> player periodically saves progress and sends final best-effort checkpoint. Resume based on server-saved position. Server validates input and access; player handles loading, errors and retries.

## P2: media processing
Admin creates asset and upload session; raw file lands in private S3-compatible bucket or local dev equivalent. Durable job record + queue, worker claims job with lease/ack, FFprobe validation, FFmpeg ABR ladder (only resolutions no larger than source; align keyframes/segment boundaries), audio/subtitles/thumbnails, HLS packaging. Validate output; publish atomically by updating database pointer only when complete. Asset lifecycle pending -> processing -> ready or failed; retry bounded; idempotency prevents duplicate publication; dead letter and cleanup of abandoned outputs. Raw and packaged storage separate. Adopt DASH only if required and tested. Keep worker unprivileged and resource bounded.

## P3: WebSockets
Room service initially single process for POC; Redis state + pub/sub for distributed operation. Store media ID, playback status, position, server timestamp, monotonic version; apply host-only commands with atomic state updates, authorization, validation and event deduplication. Broadcast snapshots/events to members. Pub/sub is transient, not durable; on reconnect or gap, retrieve authoritative snapshot. Use heartbeats, bounded outgoing queues, backpressure and expiration. Client estimates expected position from server time, corrects drift using tested threshold policy and honors browser autoplay rules. Chat: optional moderated room messages, bounded rate/length, user report/block; no private public-by-default rooms. Do not send movie bytes over WSS.

## P4: live
Authorized broadcaster -> local RTMP or SRT ingest -> live FFmpeg encoder -> HLS or LL-HLS packager/origin -> edge/player. Ingest credentials protected; live playlist rolling window, segment expiration and recovery. EPG and channel access from API; optional DVR/replay using bounded retention. Archive to P2 pipeline if licensed. LL-HLS requires compatible packager, origin, cache and player; do not claim low latency from short segments alone. WebRTC/SFU is optional and needs a separate latency/interaction requirement.

## P5: scale
Stateless API/WS replicas behind TLS reverse proxy/load balancer; shared state, database connection limits, CDN private origin, signed session/token validation, bounded queues and autoscaled workers. Read replicas only when measurements justify. CDN cache keys and authorization must not leak private content. QoE events are aggregated/minimized; avoid raw viewing histories in telemetry. Measure latency, startup time, rebuffering, errors, WS connections/drift, job age and saturation. Load test owned local/staging targets only. Do not add Kafka/Kubernetes without demonstrated need and an ADR.

## P6: production hardening
Threat model, access reviews, secure configuration, dependency checks, incident response, backup restoration, retention, deployment rollback, SLOs, operational runbooks and optional licensed DRM provider integration. DRM is not custom cryptography; entitlement is still necessary. Release only after explicit approval and verified rights, cost and infrastructure requirements.

## P1.1 implementation

apps/web renders the App Router catalogue from deterministic TypeScript
fixtures. URL state drives server-rendered results. Interactive controls
navigate to updated URLs. apps/api is the FastAPI foundation. The
diagnostics route queries FastAPI over HTTP. infrastructure/compose.yaml
defines both services and an optional PostgreSQL development profile.
P1.2 supplies schema and migration design.

## P1.2 database boundary

The API lifespan owns one synchronous SQLAlchemy engine per process.
Psycopg operations run in synchronous FastAPI handlers, leaving async
middleware free for request handling. The pool defaults to four
connections and zero overflow. Acquisition, connection and statement
timeouts default to three seconds. Request sessions close and roll back
uncommitted work. Write handlers own explicit transactions before sending
a response. Alembic and the seed use separate short-lived engines.
Liveness remains independent of PostgreSQL. Readiness checks connectivity
and the expected Alembic head. The web catalogue still uses P1.1 fixtures.

## P1.3 account boundary

The same-origin Next.js account proxy forwards allowlisted operations
to FastAPI. The database engine and session factory also serve identity.
Account management uses opaque HttpOnly credentials and server-side
sessions, independent of the public fixture catalogue.

## P1.4 public catalogue reads

Next.js server components use a validated FastAPI client with a
five-second timeout. The catalogue router validates input, the service
builds public responses and the repository queries PostgreSQL through
the existing request-scoped SQLAlchemy session. Requests explicitly
disable persistent HTTP and frontend caching. React memoization
deduplicates identical fetches within a render. The account proxy and
auth APIs remain separate. Pages display an unavailable state on
dependency failure and use database-backed empty states for valid
queries. Fixture definitions are retained for seed export and parity
tests. See ADR-021.

## P1.5 progressive playback

The catalogue still uses PostgreSQL as its authority. Title and episode
availability derives from the media source registry. The playback resolver
selects an eligible source and creates a short-lived session after login
and CSRF validation. The native player streams a protected MP4 from
FastAPI through Next.js, or opens an approved direct remote source without
application credentials. The database stores registration metadata only.
See [hybrid media sources](MEDIA_SOURCE_ARCHITECTURE.md).

P2.1 adds a private administrator workspace for TMDB catalogue imports,
metadata refresh, publication, rights inspection and source registration.
The API stages bounded uploads in temporary local files, reuses FFprobe and
decode validation, and publishes a protected MP4 source only after validation.
Private S3-compatible storage is optional for validated MP4 objects. Protected
range requests still pass through the login, playback and rights checks.

### P2.4 adaptive on-demand delivery

An opted-in ingest job validates the aligned P2.3 MP4 renditions, then
remuxes them into a single HLS master, variant playlists and two-second
fragmented MP4 segments. Alternate AAC and supported text subtitles use
their own playlists. Files live in an attempt-specific local directory or
private S3 prefix. PostgreSQL makes the package discoverable when the current
worker lease commits the ready rendition set, source and job together.
Interrupted attempts remain private and are eligible for cleanup.

New playback sessions can pin a ready package for the selected authorized
source. The browser requests every object through the existing authenticated
same-origin path. Renewal preserves the package and URL. HLS.js drives
adaptive selection and optional manual controls. Native HLS handles
selection on browsers without supported Media Source Extensions.

### P3.1 private rooms

PostgreSQL owns room lifetime, playable association, host ownership and
membership. Each API process checks the login cookie, Origin, membership
and playable eligibility before accepting a WebSocket. It releases database
connections between checks. Media delivery continues through the existing
playback service. Room sockets carry presence and heartbeat frames.

Redis uses the `streamx:rooms:v1:` namespace for temporary presence,
rate counters and Pub/Sub invalidations. Instances reload authoritative
snapshots after invalidations and check again every five seconds. Redis
Streams processing retains its existing keys and consumer groups. Each
socket sends directly with a deadline and bounded protocol buffers.

### P3.2 room timeline

Migration `0011_room_playback` adds the authoritative timeline to each
room. The PostgreSQL room row serializes concurrent commands and Redis
invalidates snapshots after commit. Room state resumes from the persisted
anchor after a reconnect. API and database clocks must be synchronized.
Playback stays in each viewer's existing HLS or MP4 session and uses a
versioned room snapshot to correct excess drift. Audio, subtitles,
quality selection and buffering remain local to each player.

### P3.3 private room collaboration

PostgreSQL stores invitations, membership removals, messages, reports and
chat preferences. Redis carries room invalidations and bounded per-account
send counters. Chat text is delivered by an authenticated, member-scoped
history read after the socket signals a revision. Each history read applies
mute and block rules. Host review can surface reported messages for
moderation. Current membership access IDs fence sockets across removal
and re-authorization. Playback sequence and authorization remain separate.

### P3.4 room failure recovery

Clients retry transient failures up to eight times with jittered
exponential backoff capped at eight seconds. Recovery waits for a fresh
snapshot and clock sample before resuming. The API uses PostgreSQL for
authoritative state, membership and permission checks after restart.
Redis presence is ephemeral. An abandoned lease ages out within 60
seconds and reconnecting clients recreate their presence. API processes
with rooms enabled sweep up to 100 expired rooms per minute per process
using skip-locked row selection. Room deletion cascades through member
and chat records.

A host disconnect leaves the last timeline in effect for connected
members. Host commands resume only after the original host reconnects.
Clients pause locally while they recover their room connection. The media
session must still be valid. On transient media authorization failures,
room clients pause and retry within the existing session expiry. Expired
media sessions require the viewer to start playback again.

The Phase 3 release keeps room recovery independent of media-worker
recovery. PostgreSQL is authoritative for room membership and timelines,
Redis Pub/Sub distributes room invalidations, and Redis Streams keeps
media work on its existing queue. Recovery rebuilds client state from
snapshots and continues to use the existing media authorization boundary.

### P4.1 live ingestion

The optional Compose live service runs a private nginx-rtmp relay and
one supervised FFmpeg child. The relay asks the loopback worker to
authorize each publisher before admitting the stream. PostgreSQL owns
channel publication, credential consumption and broadcast state. The
worker encodes a fixed H.264/AAC profile and writes an atomic sliding HLS
window. The API mounts the output read-only and authorizes every playlist
and segment request with the existing login session. VOD delivery and
watch-party control remain independent.

### P4.2 rolling live HLS

The worker validates each published media playlist and checks overlapping
variant sequences and program times before marking adaptive output live.
The API applies the existing login and live authorization check to the
master, variant playlists and segments. Variant media stays under the
broadcast's private output directory. FFmpeg retains a six-segment
playlist plus up to three older segments per rendition. The worker
enforces the shared output cap and removes the directory when the
broadcast stops.

Live TV polls channel availability and tears down the player when its
broadcast becomes unavailable. For temporary viewer failures, HLS.js
retries with a bounded backoff and can seek back near the live edge.
The timeline is local to each broadcast ID. A publisher that loses its
connection needs a fresh schedule and key.

### P4.3 Program guide, DVR and replay

Channel schedules are independent of encoder state. Scheduled times are stored
as absolute instants and shown in the viewer's timezone. The DVR uses the same
protected rolling HLS playlist and segment URLs as live playback. Pause and
seek are constrained to the player's current seekable window.

Opted-in broadcasts can retain a short private excerpt. An administrator must
approve the replay with separate rights and select a VOD playable. The excerpt
enters the existing ingestion queue, validation and source-registration flow.
The private copy expires automatically. Once published, the VOD object follows
the existing storage lifecycle, while playback is bounded by approved rights.

The supported Phase 4 development topology is one live worker and one
active broadcast per database. The API mounts live output read-only.
The live worker owns segment and private excerpt cleanup. Publisher
restart creates a new broadcast identity and timeline. The VOD worker
processes approved replays independently of live delivery.
