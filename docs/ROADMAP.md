# Roadmap and milestone gates

One milestone at a time. The first prompt authorizes only P0.1. Each milestone: plan -> implement -> test -> explain -> document -> stop. Version labels below are proposed release tags, not existing releases. Do not create tags without explicit approval.

| Milestone | Deliverable and gate |
|---|---|
| P0.1 | HTTP progressive video POC. Generate or use tiny rights-cleared fixture; localhost server supports range requests; browser HTML video plays and seeks; test 200/206 and invalid range handling, document HTTP behavior. |
| P0.2 | FFmpeg lab: inspect codec/container/bitrate/FPS via FFprobe, transcode a short synthetic clip; validate output and document before/after size and settings. |
| P0.3 | HLS lab: single rendition, playlist and segments, native/HLS.js player; inspect browser requests and prove playback/seek; explain manifest and segment formats. |
| P0.4 | Local FastAPI WebSocket lab: browser connect/send/receive, two clients, heartbeat/disconnect and reconnect; test event validation and explain handshake. |
| P0.5 | Two-browser watch sync using same authorized video, host play/pause/seek and authoritative snapshot with version/timestamp; record drift and reconnect test. |
| P0.6 | Local live ingest lab: synthetic source or OBS test pattern, local media server, HLS playback, measure approximate latency; if unavailable report blocker, not fake completion. |
| P1.1 | Initialize app modules, Compose, environment examples, health checks, lockfiles and smoke tests. |
| P1.2 | PostgreSQL schema, constraints, migrations, idempotent seed and migration verification. |
| P1.3 | Auth/session management, roles, CSRF and permission tests. |
| P1.4 | Catalogue APIs, search/pagination and admin metadata management; frontend browse/detail flows. |
| P1.5 | Private local media registry, protected MP4/Range delivery and playback sessions. Prove unauthorized resource denial. |
| P1.6 | Single-rendition HLS player, protected manifest and every segment, captions if available, playback/error UX. |
| P1.7 | Watchlist, history/resume, admin registration UI and accessibility checks. |
| P1.8 | Integrated local demo, end-to-end tests and deployment instructions; external deployment only if approved. |
| P2.1 | TMDB metadata, administrator catalogue and source controls, and bounded private uploads to local or S3-compatible storage. |
| P2.2 | Durable jobs, claim/ack, idempotency, timeout/retry/dead-letter. |
| P2.3 | Isolated FFprobe/FFmpeg workers and aligned ABR ladder; output verification. |
| P2.4 | Publish valid assets atomically, admin status, thumbnails/captions, cleanup; test failures. |
| P3.1 | Authorized private rooms, membership, WSS contract and host commands. |
| P3.2 | Authoritative state/version, clock sync, drift correction and reconnect snapshots. |
| P3.3 | Redis cross-instance fan-out, presence TTL, backpressure, deduplication; optional moderated chat. |
| P3.4 | Multi-client integration, authorization, room lifecycle, failure/load tests and metrics. |
| P4.1 | Authorized live ingest and encoder, channel metadata and protected delivery. |
| P4.2 | Live packaging and rolling playlist; player reconnect and latency measurement. |
| P4.3 | EPG, bounded DVR and optional replay archive. LL-HLS only with proven compatibility; optional WebRTC separately scoped. |
| P5.1 | Load baseline, bottleneck report, replica/proxy configuration. |
| P5.2 | Shared cache/state, protected CDN/origin design and cache correctness tests. |
| P5.3 | Queue/worker scale, database limits, QoE telemetry, metrics and traces. |
| P5.4 | Controlled load/failure test, documented cost model, scaling thresholds and runbooks. |
| P6.1 | Threat model, dependency/secret checks, permission audit and security regression tests. |
| P6.2 | Backup and restore drill, recovery objectives, privacy/retention, incident response. |
| P6.3 | CI/CD and rollback rehearsal; licensed DRM integration only if required and approved. |
| P6.4 | Release candidate review, end-to-end regression, rights/cost/operations signoff, documented limitations. |

Version mapping: P0 v0.0.x; P1 v0.1.0; P2 v0.2.0; P3 v0.3.0; P4 v0.4.0; P5 v0.5.0; P6 v0.6.0; integrated reviewed release v1.0.0. Actual versioning may change via ADR.

P1.1 includes the fixture catalogue and discovery UX alongside the
engineering foundation. P1.2 begins when approved and introduces the
relational schema, migrations and seed verification. P1.4 supplies
persistent catalogue and search APIs.
