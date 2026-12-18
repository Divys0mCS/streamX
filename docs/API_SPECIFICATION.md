# Proposed API and event contracts

Base REST path `/api/v1`. JSON, snake_case, opaque UUIDs, UTC ISO 8601 timestamps, durations/positions in integer milliseconds, pagination bounded (default 20, max 100). OpenAPI from FastAPI models. Version contract changes and update tests. Do not implement endpoints outside active milestone. No actual API yet.

## REST routes
| Method/path (under /api/v1 unless noted) | Purpose / access |
|---|---|
| GET /health/live, /health/ready (unversioned) | liveness and dependency readiness; no sensitive diagnostics |
| POST /auth/register | create viewer; validate; rate limit |
| POST /auth/login | establish session; generic invalid credentials error |
| POST /auth/logout | revoke current session, clear cookie |
| GET /auth/me | authenticated profile |
| GET /titles?q=&type=&genre=&page=&page_size= | published catalogue |
| GET /titles/{id} | published details |
| GET /titles/{id}/seasons | series seasons |
| GET /seasons/{id}/episodes | published episodes |
| POST /playback/sessions | body playable_id; authorize, select ready asset, return session/manifest path and expiry |
| POST /playback/sessions/{id}/refresh | renew if still entitled; ownership check |
| DELETE /playback/sessions/{id} | revoke own playback session |
| GET /me/progress | paginated continue watching |
| GET /me/progress/{playable_id} | resume checkpoint |
| PUT /me/progress/{playable_id} | position_ms, expected_revision; validate ownership/access and position; return revision |
| GET /me/watchlist | list saved titles |
| PUT /me/watchlist/{title_id} | idempotent add |
| DELETE /me/watchlist/{title_id} | idempotent remove |
| POST/PATCH /admin/titles, /admin/titles/{id} | admin catalogue create/update |
| POST/PATCH /admin/seasons, /admin/seasons/{id} | admin seasons |
| POST/PATCH /admin/episodes, /admin/episodes/{id} | admin episodes |
| POST /admin/media | register prepared private media; admin; validate path/manifest |
| POST /admin/media/{id}/publish | atomically select verified ready asset; admin |
| POST /admin/uploads | P2 upload session, quota/size validation |
| POST /admin/uploads/{id}/complete | P2 verify uploaded object, enqueue idempotent job |
| GET /admin/jobs/{id} | P2 job status |
| POST /admin/jobs/{id}/retry | P2 bounded admin retry |
| POST /rooms | P3 create private room with authorized playable |
| POST /rooms/{id}/join | P3 validate invitation/membership |
| POST /rooms/{id}/leave | P3 leave room |
| GET /rooms/{id}/snapshot | P3 authorized state/resync |
| GET /channels, /channels/{id}/schedule | P4 published channels and EPG |

Specify request/response models in code and tests. Use 400 malformed request, 401 unauthenticated, 403 forbidden (or consistent 404 to avoid leaking private existence), 404 not found, 409 state/revision conflict, 422 validation failure, 429 rate limit, 503 dependency unavailable as appropriate. Error shape: `{ "error": { "code": "MEDIA_NOT_READY", "message": "Media is not ready", "request_id": "..." } }`; adapt FastAPI validation errors consistently. No stack traces in responses.

### Playback example (P1, illustrative)
POST `/api/v1/playback/sessions` body `{ "playable_id": "<uuid>" }`. Response 201:
```json
{
  "session_id": "<uuid>",
  "playable_id": "<uuid>",
  "asset_id": "<uuid>",
  "delivery": "hls",
  "manifest_url": "/media/<session-id>/master.m3u8",
  "expires_at": "2027-01-01T00:00:00Z",
  "duration_ms": 60000,
  "resume_position_ms": 0
}
```
Paths are same-origin and require authenticated session + validated playback authorization for every resource. IDs alone are not authorization. Progressive MP4 may return `media_url` instead. Relative HLS child URLs must stay within authorized session path. Validate normalized path within registered asset root, reject traversal, disallow arbitrary external manifest URLs. Never put signed tokens in logs or third-party analytics. Use private/no-store as appropriate before CDN design.

## WebSocket protocol (P0.4 lab then P3 production)
Endpoint `/ws/v1/rooms/{room_id}` (P3). In production WSS, same-origin cookie/session validation, explicit Origin check, membership and entitlement before accepting; recheck authorization on commands and expiry. Do not send credentials in query strings. Versioned JSON envelopes, max size/rate and safe error handling. Event IDs unique per client, server authoritative timestamps and monotonic state versions. Host-only commands unless policy explicitly changes. Example client:
```json
{"v":1,"type":"playback.command","event_id":"<uuid>","payload":{"action":"seek","position_ms":30000,"expected_version":4}}
```
Example server broadcast:
```json
{"v":1,"type":"room.state","event_id":"<uuid>","room_id":"<uuid>","server_time_ms":1798761600000,"state_version":5,"payload":{"playable_id":"<uuid>","playing":true,"position_ms":30000,"anchor_time_ms":1798761600000}}
```
Client events: `room.sync_request`, `playback.command` (play/pause/seek), `ping`, optional `chat.send`. Server events: `room.snapshot`, `room.state`, `presence.updated`, `pong`, `error`, optional `chat.message`. Reject invalid version, unknown event, stale commands (return snapshot), unauthorized command, invalid position. Deduplicate event IDs over bounded window. Server snapshot after reconnect; clients ignore older versions and resync on gaps. Use wall-clock offset estimation for presentation and server monotonic elapsed time for duration where practical; avoid blindly trusting client clock. Bounded message queues, disconnect slow clients with documented retry/backoff, close on expired authorization. No media data in these envelopes.

## Proposed catalogue query contract

Use GET /api/v1/titles for all catalogue views, restricting industry
to bollywood or hollywood for their movie lists and type to series or
tv for the episodic views. GET /api/v1/search can delegate to the same
service. Reference endpoints GET /api/v1/genres, /languages and
/industries return stable IDs and display labels. Existing title,
season and episode detail routes remain the resource hierarchy.

Accept q, genres, industry, language, country, type, year, from, to,
sort, page and page_size. OR repeated genre choices within the genre
filter and AND across categories. Apply deterministic ID tie-breaking
after the requested sort. Bound queries and page size, return total
and page metadata, and expose published results only. See
CATALOGUE_DESIGN.md for the fixture version of the contract. P1.1
implements health and metadata. These catalogue routes remain proposed.

## P1.2 operational readiness

GET /api/v1/ready returns HTTP 200 with status ready and database ready
when PostgreSQL responds and the expected Alembic head is installed.
HTTP 503 returns status not_ready and a database value of unconfigured,
unavailable or migration_required. Liveness endpoints remain independent.
Readiness responses omit connection details and are not cached. The
diagnostics page fetches live state server-side.

## P1.3 implemented account routes

Under /api/v1, register accepts email, display_name and password and returns
202 with status accepted. Login accepts email and password, starts a
session and returns a profile. GET /auth/me returns the current profile.
GET /auth/csrf returns a transient CSRF token. PATCH /users/me updates
display_name. POST /auth/logout and /auth/logout-all return 204. GET
/auth/admin-check requires the admin role. Account routes are served by
the same-origin browser proxy. 401 signifies a missing session or invalid
credentials, 403 a CSRF or role rejection, 413 a body limit, 422 invalid
fields, 429 rate limiting and 503 dependency unavailability.

## P1.4 implemented public catalogue

All paths below are anonymous under `/api/v1/catalogue`.

| GET path | Payload |
|---|---|
| /titles, /search | items, total, page, page_size, pages, has_next, has_previous |
| /titles/{slug} | Public title metadata |
| /genres, /industries, /languages, /countries | Ordered slug and display-name reference items |
| /references | All four bounded reference lists |
| /titles/{slug}/seasons | Ordered season IDs, numbers and names |
| /seasons/{id}/episodes | Ordered episode IDs, numbers, names, optional synopsis and duration_ms, playback_available |

Titles include ID, slug, title, description, type, industry, genres,
language, declared audio and subtitles, production countries, year,
optional duration_ms, classification, artwork and playback_available.
No storage key or delivery credential is projected. P1.4 always
reports playback_available false because catalogue publication does
not grant playback and no protected delivery route is implemented.

List and search accept genres as comma-separated slugs, industry, type
(movie, series or tv), language (original), country, audio and subtitles
(declared), year, from, to, q, sort, page and page_size. Years span
1888–2200 and range bounds are inclusive. Genres are ORed. Categories
and search words are ANDed. An exact year must fall inside any supplied
range. q is at most 120 characters and uses case-insensitive literal
substring matching against name, synopsis, genre, industry and original
language. Percent and underscore are literal characters. The sort
allowlist is popular, added, latest, oldest, rated, az and za. Ordering
uses a name and UUID tie-breaker. page defaults to 1 and is bounded to
1000. page_size defaults to 20 and is bounded to 50. An in-range
page number beyond the results returns an empty page and the real total.
Offset pagination can shift when catalogue records change between requests.

Season and episode subresources take page with a fixed 50-row page size.
Episodes optionally take title_slug to verify the requested parent title.
Unknown reference slugs, invalid filters and contradictory years return
422. Unpublished and missing titles or parent resources return 404.
Database failure returns 503 with a safe request ID. All catalogue
responses have Cache-Control no-store.

Example query tested against PostgreSQL:
`/titles?industry=hollywood&genres=mystery,science-fiction&year=2025&language=english`.
The response contained one title, Signal Beyond, with English original
language, declared English and Hindi audio and playback unavailable.

## P1.5 protected playback

| Method and path | Result |
|---|---|
| POST /api/v1/playback/sessions | 201, accepts a JSON object with a playable_id UUID |
| GET /api/v1/playback/sessions/{id} | 200, current descriptor for the owning login |
| DELETE /api/v1/playback/sessions/{id} | 204, revokes the owning login's playback session |
| GET or HEAD /api/v1/playback/sessions/{id}/media | Local MP4, 200 or 206, or 416 for an unsupported or invalid range |

The descriptor includes id, source_type, player, playback_available,
expires_at, reference, capabilities and attribution. For local sources
the browser reference is a same-origin Next.js relay. For the remote demo
it is the fixed loopback media URL. No private object keys are returned.
State changes require the existing cookie, Origin and CSRF checks. Missing
credentials return 401. Unknown or ineligible sessions and protected media
return 404. Bad input is rejected and the per-login cap can return 429.
Public title and episode responses use playback_available with a playable_id
when eligible. Movie details can include an independent official destination.
See [HTTP delivery](MEDIA_DELIVERY.md).

## P1.6 HLS and renewal

| Method and path | Result |
|---|---|
| POST /api/v1/playback/sessions/{id}/renew | 200 descriptor for the same valid session and source |
| GET or HEAD /api/v1/playback/sessions/{id}/hls/index.m3u8 | Protected VOD playlist, `application/vnd.apple.mpegurl` |
| GET or HEAD /api/v1/playback/sessions/{id}/hls/partNNNN.ts | Registered MPEG-TS segment, `video/mp2t` |

HLS descriptors use `player: "hls"` and `source_type: "local_hls"` or
`"remote_hls"`. Local HLS references use the same-origin playback relay with
relative segment references. Remote references point to the fixed opt-in
synthetic origin. Each local request needs a valid owning login, active
playback session, published title and eligible source. Wrong owners, expired
sessions and out-of-package objects return 404, with 401 for missing or
invalid login. Renewal has no request body and uses the existing Origin
and CSRF checks. MP4 descriptors and routes retain their previous shape.

## P1.7 watchlist and viewing history

All routes below require the existing login cookie. Mutations require
the existing Origin and CSRF checks. Private responses use no-store.

| Method and path | Contract |
|---|---|
| GET /api/v1/library/watchlist | Private saved title list |
| GET /api/v1/library/watchlist/{title_id} | Returns `saved` |
| PUT or DELETE /api/v1/library/watchlist/{title_id} | Save a published title or remove it, idempotent 204 |
| GET /api/v1/library/history | Recent active entries, with optional `mode=continue` for playable unfinished entries |
| DELETE /api/v1/library/history/{playable_id} | Clears one private history entry, idempotent 204 |
| GET /api/v1/playback/sessions/{id}/progress | Position, completion, revision, verified duration, and next eligible episode |
| PUT /api/v1/playback/sessions/{id}/progress | Requires `revision`, `write_id`, `position_ms` and optional `completed` |

List routes take `page` (1–100) and `size` (1–50) and return `items` and
`has_next`. Progress starts at revision null for an unseen playable. A
new successful write returns its UUID write ID as the revision. Replaying
the current write ID returns the same result. A stale revision returns
409. The position must be an integer in milliseconds within verified media
duration. Completion requires at least 95 percent of the verified duration
and stores the final duration as the position. Playback without verified
progress capability remains available but its progress route returns 404.

## P2.1 administration

Every admin endpoint requires the existing administrator session. Mutations
also require Origin and CSRF validation. Responses use no-store.

| Route under /api/v1/admin | Purpose |
|---|---|
| GET /inventory | Paginated catalogue and explicit industry choices |
| GET, PATCH /titles/{id} | Private details, source provenance and metadata/publication changes |
| GET /tmdb | Movie/TV search, trending or popular results with page 1–500 |
| POST /tmdb | Import or refresh one provider title, one region and up to five seasons per call |
| PUT /uploads/{playable_id} | Stage a bounded MP4 and return a job with HTTP 202 |
| GET /jobs or /jobs/{id} | List jobs or read status, phase progress, attempts, error, and result source |
| POST /jobs/{id}/retry or /jobs/{id}/cancel | Retry a dead job or cancel a queued/running job. Cancel also discards a dead job. |
| DELETE /sources/{id} | Revoke authorization for the source |

Uploads require a known length, up to 128 MiB, and a JSON
`X-StreamX-Provenance` header with rights holder, license, origin and
confirmation. Optional `X-Content-SHA256` verifies a caller-provided digest.
The response returns the job ID and server-computed digest. A successful job exposes the registered source ID. The public
`GET /api/v1/catalogue/titles/{slug}/provider` projection includes only
published metadata. Provider availability confers no playback authorization.

P2.3 accepts `transcode=true` on admin uploads. Job status reports the
requested heights and, after validation, private rendition dimensions,
target bitrate, duration, size, checksums, keyframe timestamps, track counts,
and thumbnail metadata. The status response carries no private object URL.

### Adaptive HLS

For a selected private MP4 source with a ready P2.4 package, playback
descriptors report `player: "adaptive_hls"` and a reference ending in
`/abr/master.m3u8`. The `source_type` still identifies the registered
provenance source. Quality, alternate audio and subtitle capabilities reflect
the verified package. Browser support determines which controls are shown.

`GET` and `HEAD /api/v1/playback/sessions/{id}/abr/{name}` serve registered
master, variant, audio and subtitle playlists, initialization objects,
fragments and WebVTT. References are relative and flat. Each request checks
session ownership, expiration, revocation, publication, source eligibility
and package membership. Responses are private and non-cacheable. GET and HEAD
support full or single-range responses (200, 206, 416). Anonymous requests
return 401. Ineligible sessions and unknown objects return 404.
The existing MP4 and single-rendition routes remain available.

## P3.1 private rooms

`GET /api/v1/rooms` lists the current user's open rooms.
`POST /api/v1/rooms` accepts `playable_id` and returns the room plus a
one-time-displayed invitation code. `POST /api/v1/rooms/join` accepts
`invitation` and returns the room for the authenticated member.
`POST /api/v1/rooms/{id}/leave` removes a participant. Hosts use
`DELETE /api/v1/rooms/{id}` to close the room. Writes require the existing
CSRF token and allowed Origin. Unknown, private and ineligible rooms
return 404. Role violations return 403, room capacity conflicts return 409
and excessive writes return 429. Room operations are limited to 24 writes
per account per minute. Rooms expire after eight hours and support up to
12 members including the host.

`/api/v1/rooms/{id}/socket` requires the login cookie and an exact allowed
Origin. Clients send `{"version":1,"type":"ping"}` every 15 seconds.
The server responds with `pong` and sends version 1 `snapshot` events
containing the room and participant display names, roles and online status.
No message is accepted for room mutation or playback control. Frames are
limited to 1 KiB in the application and 12 inbound frames per 10 seconds.
The server closes idle sockets after 45 seconds and rechecks login
and membership within five seconds. Established sockets close with
4401 on login revocation or expiry and 4404 on closure or loss of access.
Redis invalidations are best effort and have no replay history.

### P3.2 room playback

Room snapshots include `playback` with `sequence`, `position_ms`, `playing`
and `anchored_at_ms` (UTC Unix milliseconds). The expected position advances
at 1× from the anchor while playing. A `ping` may provide an integer `echo`
and then receives both the echo and `server_at_ms` in its `pong`.

A host sends `{"version":1,"type":"playback_command","action":"seek",
"base_sequence":0,"position_ms":3000}`. Actions are `play`, `pause` and
`seek`. Only seek supplies a position, bounded by the verified source
duration. A `playback_result` carries the latest state and an acceptance
flag. Rejections identify stale sequences, missing host permission or an
out-of-range target. Successful commands increment the sequence once.
Participants ignore older revisions. The WebSocket grants room access
only. Each viewer still needs an independent playback session.

### P3.3 room collaboration

All collaboration endpoints use `/api/v1/rooms/{room_id}` and require room
membership. HTTP writes also require CSRF. Host-only `POST /invitation`
rotates the code and `DELETE /invitation` revokes it. Codes expire after
30 minutes or at room expiry. `POST /members/{user_id}/remove` disconnects
the participant and revokes the current invitation. `POST
/members/{user_id}/restore` permits a future invitation-based join.

Send `{"version":1,"type":"chat_send","text":"Hello"}` on the room socket.
Chat accepts one nonempty line of up to 240 characters and six sends per
account per ten seconds across instances. `chat_result` acknowledges the
send or reports throttling. A change in the snapshot's `chat_revision`
prompts clients to refresh `GET /chat`. History returns at most 25 rows per
page, newest first, with a `before` cursor for older rows. The host can
use `GET /chat?review=true` for reported messages and
`DELETE /chat/{message_id}` for moderation.

`POST /members/{user_id}/preference` sets `muted` and `blocked` booleans.
Mute hides the target's messages for the viewer. Block hides chat between
the two members. Neither changes their ability to enter the room or play
media. `POST /chat/{message_id}/report` accepts `abuse`, `spam` or
`other` as `reason`. A member can report a visible message by another
member once. Hosts review report counts. History retains at most 300 messages
per room and excludes expired messages.

### P3.4 room recovery

Snapshots include a connection-local, increasing `delivery` number.
This is separate from the persisted playback sequence and chat revision.
The same membership and media eligibility checks apply to every new
connection. A `ping` with `refresh: true` requests a full authoritative
snapshot after its pong. Optional `corrections` and `drift_ms` fields
report bounded client measurements for the previous heartbeat interval.
`GET /api/v1/rooms/{room_id}/status` returns 204 for an eligible member,
401 for expired authentication, or 404 for unavailable membership. This
read carries no room state and lets clients distinguish a failed upgrade
from revoked access. Dependency and heartbeat interruptions use retryable
socket close code 1013. There is no event replay.

### P4.1 live channels

`GET /api/v1/live/channels` lists up to 50 published channels and their
latest state: scheduled, live, offline or failed. `GET
/api/v1/live/broadcasts/{id}/{name}` requires an active login session,
a published channel and a live broadcast with a fresh worker heartbeat.
Only `live.m3u8` and numbered MPEG-TS segments are served. Responses
are non-cacheable.

Administrators can list and create channels at `/api/v1/admin/live/channels`,
edit at `POST /channels/{id}` under that admin prefix, and schedule at
`POST /channels/{id}/broadcast`. Scheduling requires an authorization
attestation and rights note. The response displays a stream key once.
Its database digest expires after ten minutes and is consumed on
successful RTMP publish. `DELETE /broadcasts/{id}` under the admin
prefix revokes an unused key or terminates an active broadcast.
All mutations require the existing Origin and CSRF checks. Scheduling
a second active broadcast returns 409.

### P4.2 live HLS variants

The existing `live.m3u8` URL returns a media playlist in single-rendition
mode and a master in adaptive mode. The master references `v0.m3u8` and
`v1.m3u8` with numbered segments in the corresponding namespace. All
requests use the same authenticated live delivery rules. Restarting ingest
creates a new broadcast ID. Older broadcast URLs remain unavailable.

### P4.3 Program guide and replay

- Public `GET /api/v1/live/channels/{id}/guide` lists current and upcoming
  programs on a published channel within the next 24 hours.
- Administrators use `GET` and `POST /api/v1/admin/live/channels/{id}/programs`
  and `DELETE /api/v1/admin/live/channels/{id}/programs/{program_id}`.
  Send titles and start/end timestamps with explicit UTC offsets. Overlapping
  programs on the same channel return 409. Programs may share an endpoint.
- Broadcast scheduling accepts `archive_replay`. Administrators use
  `GET /api/v1/admin/live/replays` to list pending excerpts and
  `POST /api/v1/admin/live/broadcasts/{id}/replay` to approve a VOD ingestion job.
  Approval requires a destination playable, rights attestation. Playback rights expire at the excerpt’s recorded deadline.
  Repeating an accepted approval returns the existing job.
- All administrative mutations require the normal session and CSRF checks.
  DVR uses the existing authenticated media URLs. Expired segments return 404.
