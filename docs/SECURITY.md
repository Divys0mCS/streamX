# Security, privacy and content rights

## Scope and trust boundaries
All testing uses localhost or explicitly authorized staging targets and synthetic, self-owned, public-domain or licensed media. No third-party protected stream acquisition, account sharing, DRM circumvention, downloading protected video, extracting tokens or scanning external services. Do not add public uploads, public chat or real payment until separately scoped. External deployment requires rights, operational and privacy review.

## Baseline from Phase 1
- Identity: maintained password hashing (Argon2id), unique normalized email, generic login failures, throttling, strong secret generation and rotation plan. No plaintext passwords or tokens stored/logged. Admin role assigned only via authorized bootstrap; registration cannot select admin.
- Sessions: random opaque token, digest server-side, HttpOnly cookie, Secure on HTTPS, SameSite appropriate for flow, expiry/revocation, rotate on login, CSRF defense for mutations (token and/or strict origin checks with documented threat model). Local HTTP dev exception documented, never production default. Never store sensitive session tokens in localStorage.
- Authorization: enforce viewer/admin and ownership on server; catalogue publish status and asset entitlement; media path/session authorization at every manifest/segment/file fetch. Protect private storage, no direct public mount. Object references are not permissions.
- Validate bounded inputs, normalized filesystem paths, storage keys and filenames; reject traversal and unexpected file types. No arbitrary URL fetch or shell interpolation. FFmpeg runs on approved local fixtures first, then isolated least-privilege workers; use argv arrays, resource/time limits, restricted network, safe temp dirs, and clean up.
- Same-origin default; explicit CORS allowlist if needed, no wildcard with credentials. TLS in deployment. Rate limits for auth/playback/admin/WSS; bounded body sizes, pagination and queues. Secure headers/CSP appropriate to media player; review browser errors rather than disabling protections.
- `.env.example` contains placeholders only, gitignore real environment files, generated media and logs. Use safe defaults; fail closed for missing production config. Audit admin changes with minimal metadata. No raw viewing history, secrets or media URLs with credentials in logs.

## Later phases
P2: private buckets, constrained signed upload, ownership, quotas, object validation, isolated worker, no public object ACL; idempotent jobs and cleanup. P3: WSS origin/session checks, per-message role checks, invite expiry, room membership revocation, event schema validation, backpressure, moderation/report/block if chat implemented. P4: authorized ingest credentials, protected playback, replay retention, no public ingest endpoints by default. P5: CDN authorization before cached response, no cache bleed between entitlements, private origin with network controls, secret management, least privilege, secure observability. P6: dependency scanning, threat model, incident procedures, restore rehearsal, privacy and retention policy; integrate licensed DRM only if required (no custom DRM or bypass).

## Test cases
Unauthenticated and cross-user media/metadata access denied; expired/revoked sessions denied; role escalation rejected; CSRF and disallowed origin rejected; traversal/invalid path denied; secret redaction; invalid range safe; malformed uploads bounded; WS unauthorized commands, oversized events, reconnect after revocation; cache entitlement isolation; recovery drills. Test on own environment only. Document known limitations and do not claim production readiness from a local MVP.

P1.3 implements the local account threat model, credential and cookie
handling, CSRF validation, process-local request limits and role
revocation described in [authentication](AUTHENTICATION.md). Email
verification, reset, distributed rate limits, deployment TLS and
monitoring are outside this local milestone.

## P1.5 media boundary

Playback writes reuse login and CSRF checks. Reads require the same owning
login and recheck publication and source rights. Streaming releases the
database connection before returning bounded media chunks. File keys are
digest-shaped and resolved inside an operator-controlled private root.
The native player uses a restricted media policy and credentialless remote
requests. The demo origin is opt-in, exact-address loopback only, and
rejects application credentials. Arbitrary remote fetches and embeds are
outside the delivery API. Production deployments must suppress or redact
playback URLs in access logs. A protected range already in flight, buffered
bytes and a directly reachable provider URL cannot be recalled.

## P1.7 private library boundary

Derive library ownership from the authenticated login and the playable for
progress from the authorized playback session. Require CSRF for mutations.
Only sources with a verified duration and supported playback events can
submit progress. Validate positions server-side and serialize concurrent
writes against the user's current revision. Deleted entries retain only
an ownership key and a fresh conflict marker, with position, duration and
viewing timestamp cleared. Private endpoints use no-store and the home
page fetches personal data in the browser. Exit updates are best effort and
can be dropped if another write is in flight or the session is invalid.

P2.1 administrator requests use existing role, cookie, Origin and CSRF
controls. TMDB bearer credentials and dedicated S3 credentials are server
only. The TMDB adapter uses a fixed HTTPS origin without redirects.
Uploads use bounded temporary staging, checksums, validated media, and
private object keys. S3 endpoints require HTTPS outside loopback. Use a
private bucket, least-privilege permissions and TLS verification. Inventory
responses omit storage keys and credentials. Storage and database updates
span distinct systems, so crash cleanup should reconcile orphaned objects.

P2.2 delivers job IDs only through private Redis. Raw files and provenance
stay in protected staging and PostgreSQL. Job mutations reuse administrator
authorization and CSRF. Workers verify the staged checksum and require a
current lease and active administrator before source publication.
