# Proposed database design (P1+)

No database required for P0. Use PostgreSQL with Alembic. UUID primary keys generated consistently, UTC timestamptz, foreign keys, explicit uniqueness, check constraints, indexes for real query patterns. Use transactions for state changes; review cascading deletion carefully. Do not store video blobs or plaintext credentials. This is a logical proposal, not existing schema.

## P1 tables
| Table | Core fields and constraints |
|---|---|
| users | id, email_normalized unique, display_name, password_hash, role (viewer/admin), status, created_at, updated_at |
| sessions | id, user_id FK, token_digest unique, expires_at, revoked_at, created_at; index token_digest and expiry |
| titles | id, slug unique, type (movie/series), name, synopsis, release_year, poster_key nullable, status (draft/published/archived), timestamps |
| genres | id, name unique |
| title_genres | title_id FK, genre_id FK, composite PK |
| seasons | id, title_id FK (series only, validate), season_number positive, name nullable; unique(title_id, season_number) |
| episodes | id, season_id FK, episode_number positive, name, synopsis, status, release_date nullable; unique(season_id, episode_number) |
| playables | id, movie_title_id nullable FK unique, episode_id nullable FK unique; exactly one non-null; movie_title must be movie (service/constraint validation) |
| media_assets | id, playable_id FK, version positive, status (draft/ready/failed/retired), duration_ms positive when ready, mp4_key nullable, manifest_key nullable, created_at; unique(playable_id, version) |
| active_media | playable_id PK/FK, asset_id unique FK; enforce asset belongs to same playable via composite FK or equivalent transaction + constraint; active asset must be ready |
| subtitle_tracks | id, asset_id FK, language, label, storage_key, format; unique(asset_id, language, label) |
| watch_progress | user_id FK, playable_id FK, position_ms >=0, completed, updated_at, revision; composite PK(user_id, playable_id), index(user_id, updated_at) |
| watchlist | user_id FK, title_id FK, created_at; composite PK(user_id, title_id) |
| playback_sessions | id, user_id FK, playable_id FK, asset_id FK, expires_at, revoked_at, created_at; verify relationships, ownership and expiry |

Use separate playable entities so progress and sessions address a movie or an individual episode rather than an entire series. Published catalogue must not expose unpublished episodes or assets. Never return internal storage keys to unauthorized clients. Use media duration to clamp or reject invalid progress. Concurrent checkpoints need an explicit revision/idempotency policy; seeking backwards is legitimate, so do not blindly enforce monotonically increasing position. Keep active media references consistent during publication.

## P2 extensions
- uploads: owner/admin, raw_key, expected_size, checksum if used, expiry, status.
- processing_jobs: asset_id, job_type, idempotency_key unique, status, attempts, max_attempts, lease_until, error_code, timestamps.
- media_renditions: asset_id, width, height, codec, bitrate, playlist_key, audio track references; uniqueness for variant identity.
- audit_events: actor, action, target, timestamp, safe metadata; no tokens or personal viewing details by default.

## P3 extensions
- rooms: id, owner_id, playable_id, visibility private by default, status, created_at, expires_at.
- room_members: room_id, user_id, role, joined_at, revoked_at; composite key.
- invite records: digest, expiry, allowed use count, revoked_at; no plaintext invite stored.
- Redis keys for hot room snapshot, presence and event fan-out. Decide atomic state strategy in ADR; persistence/recovery semantics explicit. Chat persistence optional, not default; document retention if added.

## P4 extensions
- channels: id, name, slug, status, access policy.
- live_events: channel_id, title, scheduled_start/end, actual_start/end, ingest state.
- replay_assets: live_event_id, asset_id, retention expiry.
- ingest credentials stored as digest or secret reference as appropriate, not plaintext in database.

## Migration and data handling
Each change gets a reversible migration where safe; destructive changes require backup and approval. Test empty DB upgrade, representative seeded DB upgrade and rollback behavior. Seed tiny synthetic metadata; no real user credentials or content. Bootstrap an admin through explicit local setup (no hard-coded default password). Use indexes on normalized catalogue filters/search as measured; add full text search only when justified. Document retention, deletion and backup restoration before external deployment.

## Catalogue taxonomy extension

Keep the P1 title, playable, season, episode and asset relationships.
Plan stable film_industries, languages and countries reference IDs.
Titles reference their industry and original language independently.
Use title_countries for co-productions and preserve title_genres for
multi-genre membership. Media asset audio tracks can associate multiple
languages and identify original, dubbed or descriptive tracks.
Subtitle tracks continue to belong to the media asset with a language
reference. Preserve editorial classification independently of industry
and content type. Extend title types to movie, series and tv so episodic
TV and web series can share the season and episode model. P1.2 designs
constraints and migrations. P1.4 implements catalogue reads.
