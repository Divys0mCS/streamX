# Testing and acceptance

Use synthetic media, isolated test data and local/authorized test services. No real users, credentials, copyrighted assets or third-party traffic. Test reports must distinguish passed, failed, skipped and not run, with commands and environment. Manual browser checks cannot be represented as automated tests. No fake benchmarks.

| Phase | Required evidence |
|---|---|
| P0.1 | Valid fixture, HTTP full GET 200, satisfiable single byte range 206 with correct Content-Range/length, unsatisfiable range 416 with Content-Range, HEAD, browser playback/seek manual or automated; documentation of unsupported multipart ranges if applicable. Bind localhost. |
| P0.2 | FFprobe input/output metadata, successful transcode, playable output and clear error on invalid input. |
| P0.3 | Manifest references existing segments, correct MIME, browser playback/seek, segment requests visible; no proprietary stream assets. |
| P0.4 | Two clients exchange event; disconnect/reconnect, invalid payload handling and local test. |
| P0.5 | Two clients play/pause/seek and late join/reconnect; measured drift with test conditions. |
| P0.6 | Local live test source playback, rolling playlist behavior, measured latency or recorded blocker. |
| P1 | Unit tests for validation/auth; database migrations from empty DB; API permission/integration tests against PostgreSQL; end-to-end registration, admin media registration, catalogue, playback, progress resume and watchlist; unauthorized manifest/segment/MP4 denied. |
| P2 | Job idempotency, retries, corrupt input, worker crash/reclaim, output alignment/manifest checks, failure never publishes; successful multi-variant playback. |
| P3 | Host authorization, malformed events, atomic version updates, multiple clients and replicas, stale/duplicate events, reconnect/gap snapshot, drift and slow-client behavior. |
| P4 | Ingest authorization, encoder restart, rolling playlist, playback reconnect, EPG/replay permissions and expiry, latency measurement. |
| P5 | Controlled load profile, p50/p95/error rate, rebuffer/startup metrics, WS scaling/drift, queue lag, cache correctness, failover/recovery with resource limits. |
| P6 | Threat model review, dependency scan with triage, access regression, backup restore, CI/CD rollback rehearsal and release regression. |

## P0.1 specific manual procedure
Start localhost server, load demo page, verify video plays before complete download where browser behavior permits, seek forward/back and observe Network panel requests. A browser may fetch a larger range or entire small fixture; prove range support separately through HTTP tests. Record actual behavior, not expected screenshots. Use a short generated test clip (prefer 5–15 s) and keep generated media out of Git. If FFmpeg or browser missing, record blocker and provide exact next steps; do not fetch unknown binaries. If a browser cannot be launched automatically, give manual verification instructions and label result pending.

## Quality gates
Python lint and tests; frontend lint, type checks, tests and production build when frontend exists; migrations and compose smoke test when relevant. Add CI when justified. Test both positive and negative paths. Keep unit tests fast and integration dependencies explicit. Track performance against declared local hardware, data size, concurrency and media encoding; report observed values and caveats. No blanket coverage percentage as substitute for meaningful tests.

## Milestone report template
- Active milestone and status (complete / partial / blocked)
- Changed files and design explanation
- Commands run and actual outcomes (counts if known)
- Acceptance criteria evidence per item; manual checks remaining
- Security and rights review, known defects, assumptions
- Reproduction steps, rollback notes, proposed next milestone
- Confirmation that no unauthorized scope was implemented
