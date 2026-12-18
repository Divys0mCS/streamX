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

## P1.2 implemented catalogue and media schema

The earlier table proposal includes later milestones. The realized
P1.2 schema is the 16 tables below plus Alembic's version table.
The complete PostgreSQL column, constraint, index and deletion inventory
is in [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md).

| Tables | Role |
|---|---|
| industries, genres, languages, countries, classifications | Slug-keyed dictionaries with unique display names |
| titles | One record per movie, web series or TV show |
| title_genres, title_countries | Composite-key metadata associations |
| declared_audio_languages, declared_subtitle_languages | Catalogue label relationships only |
| seasons, episodes | Numbered children with unique sibling numbers |
| playables | Owns a movie or episode through an exclusive choice |
| media_assets | Versioned storage and processing metadata for one playable |
| audio_tracks, subtitle_tracks | Tracks attached to a specific asset |

~~~mermaid
erDiagram
    industries ||--o{ titles : classifies
    languages ||--o{ titles : original
    classifications ||--o{ titles : rates
    titles ||--o{ title_genres : has
    genres ||--o{ title_genres : tags
    titles ||--o{ title_countries : has
    countries ||--o{ title_countries : produces
    titles ||--o{ declared_audio_languages : declares
    languages ||--o{ declared_audio_languages : identifies
    titles ||--o{ declared_subtitle_languages : declares
    languages ||--o{ declared_subtitle_languages : identifies
    titles ||--o{ seasons : groups
    seasons ||--o{ episodes : contains
    titles o|--o| playables : movie_owner
    episodes o|--o| playables : episode_owner
    playables ||--o{ media_assets : versions
    media_assets ||--o{ audio_tracks : contains
    media_assets ||--o{ subtitle_tracks : contains
    languages ||--o{ audio_tracks : identifies
    languages ||--o{ subtitle_tracks : identifies
~~~

Composite foreign keys validate the referenced title kind for season and
movie ownership. The playable CHECK requires exactly one valid owner.
Catalogue duration and media duration checks operate independently.
Ready assets require a duration and storage key. File existence and
media verification belong to a future processing service. Reference and
content deletion use restrict where dependent records need explicit
cleanup. Title label associations and asset tracks cascade with their
owning record. ORM writes and seed updates use UTC-aware PostgreSQL
timestamps. Direct SQL writers must maintain updated_at themselves.

Unique indexes already cover slug, numbered children and asset versions.
Secondary indexes cover title kind, industry, original language, release
year, added_on plus ID, and genre-to-title lookup. P1.4 can query selected
genres via a subquery or EXISTS with IN, then combine industry, language
and other categories with AND. Validate query plans against realistic
data before adding composite filter indexes.

Reviewed migration `0001_catalogue` creates the schema. Use Alembic,
including for test setup. The seed refreshes the fourteen fixture UUIDs
derived using UUIDv5 from existing fixture IDs. It owns their managed
labels and relationships, and retains unrelated rows. Renaming an ID or
changing a title's kind requires an explicit migration if it already has
dependent season or playable records. Seeded seasons/episodes are fictional.
No media asset or physical track is seeded. Generate the reviewed fixture
snapshot with `node scripts/export_catalogue_fixtures.mjs`.

P1.3 can add identity and session tables without coupling identity to
the catalogue. P1.4 owns catalogue query contracts and replacing the
frontend fixture adapter. Asset publication, progress and watchlist
remain later work under their existing gates.

P1.3 implements the identity tables through Alembic 0002_identity.
See [identity and session schema](AUTHENTICATION.md#identity-and-persistence).
The earlier conceptual sessions table is realized as login_sessions.

P1.4 revision `0003_public_catalogue` adds a false-by-default publication
flag and optional episode synopsis and duration. It publishes the 14
original fixture UUIDs during upgrade. Fresh fixture inserts are
published by the seed. Re-seeding respects explicit publication changes.
All title and child queries require a published parent. PostgreSQL
search uses escaped, bound ILIKE patterns and EXISTS for associations.
The existing catalogue indexes suffice for this dataset. Reassess
full-text search or trigram indexes with representative data.

## P1.5 migration

Revision `0004_media_sources` adds source registry and playback session
tables. Existing catalogue and identity migrations remain unchanged.
Use the normal `alembic upgrade head` and `alembic check`. Test downgrade
to `0003_public_catalogue` only on a disposable database. This drops P1.5
registry and playback-session data while preserving the earlier schema.
Video files are separate from migrations and backups of database metadata.

## P1.7 private library migration

Revision `0005_viewing_library` adds `watchlist_items` and
`viewing_progress` with composite ownership keys, foreign keys and bounded
progress constraints. It adds optional verified duration to remote source
metadata. Earlier revisions remain unchanged. Local sources reuse their
registered asset duration. To enable history on older remote demonstration
registrations, re-run their documented MP4 and HLS registration commands
with the original authorized specimens. Upgrade with `uv run alembic upgrade
head` in apps/api. Downgrading to `0004_media_sources` removes P1.7 data.

Migration `0006_content_ingest` adds an import mapping keyed by TMDB media
kind and provider ID, plus an administrator audit table. Titles, seasons
and episodes retain stable IDs across refreshes. Region refreshes preserve
other saved regions. New imports are unpublished, and refreshes preserve
publication state. Store database backups and private object backups
separately.

Migration `0007_media_jobs` adds durable media jobs, attempt counts,
progress, lease ownership, dispatch timestamps and source references.
Back up the private staging directory alongside PostgreSQL while work is
queued or failed. Redis can be rebuilt from the job rows. The dead-letter
stream is an operational notification and PostgreSQL retains the job outcome.

Migration `0008_private_renditions` adds optional job rendition heights
and journals per-attempt output namespaces in `rendition_sets`. Only one
validated set can become ready for a job. A failed or abandoned attempt
can be reconciled independently of the original uploaded source.
