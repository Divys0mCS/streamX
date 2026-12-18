# P1.2 realized schema

Introspected from PostgreSQL 17.10 at Alembic revision `0001_catalogue`. FK arrows in the diagram run from child to parent.

## audio_tracks

| Column | PostgreSQL type | Required |
|---|---|---|
| role | VARCHAR(16) | yes |
| asset_id | UUID | yes |
| language | VARCHAR(48) | yes |
| track_number | INTEGER | yes |
| storage_key | VARCHAR | no |
| id | UUID | yes |
| created_at | TIMESTAMP | yes |
| updated_at | TIMESTAMP | yes |

- Primary key · id
- Foreign key · (asset_id) → media_assets (id), delete CASCADE
- Foreign key · (language) → languages (slug), delete RESTRICT
- Unique · asset_id, track_number
- Check · `track_number >= 0`
- Check · `role::text = ANY (ARRAY['original'::character varying, 'dub'::character varying, 'descriptive'::character varying]::text[])`

## classifications

| Column | PostgreSQL type | Required |
|---|---|---|
| slug | VARCHAR(48) | yes |
| name | VARCHAR(80) | yes |

- Primary key · slug
- Unique · name

## countries

| Column | PostgreSQL type | Required |
|---|---|---|
| slug | VARCHAR(48) | yes |
| name | VARCHAR(80) | yes |

- Primary key · slug
- Unique · name

## declared_audio_languages

| Column | PostgreSQL type | Required |
|---|---|---|
| title_id | UUID | yes |
| language | VARCHAR(48) | yes |

- Primary key · title_id, language
- Foreign key · (language) → languages (slug), delete RESTRICT
- Foreign key · (title_id) → titles (id), delete CASCADE

## declared_subtitle_languages

| Column | PostgreSQL type | Required |
|---|---|---|
| title_id | UUID | yes |
| language | VARCHAR(48) | yes |

- Primary key · title_id, language
- Foreign key · (language) → languages (slug), delete RESTRICT
- Foreign key · (title_id) → titles (id), delete CASCADE

## episodes

| Column | PostgreSQL type | Required |
|---|---|---|
| season_id | UUID | yes |
| number | INTEGER | yes |
| name | VARCHAR(180) | yes |
| id | UUID | yes |
| created_at | TIMESTAMP | yes |
| updated_at | TIMESTAMP | yes |

- Primary key · id
- Foreign key · (season_id) → seasons (id), delete RESTRICT
- Unique · season_id, number
- Check · `number > 0`

## genres

| Column | PostgreSQL type | Required |
|---|---|---|
| slug | VARCHAR(48) | yes |
| name | VARCHAR(80) | yes |

- Primary key · slug
- Unique · name

## industries

| Column | PostgreSQL type | Required |
|---|---|---|
| slug | VARCHAR(48) | yes |
| name | VARCHAR(80) | yes |

- Primary key · slug
- Unique · name

## languages

| Column | PostgreSQL type | Required |
|---|---|---|
| slug | VARCHAR(48) | yes |
| name | VARCHAR(80) | yes |

- Primary key · slug
- Unique · name

## media_assets

| Column | PostgreSQL type | Required |
|---|---|---|
| playable_id | UUID | yes |
| version | INTEGER | yes |
| status | VARCHAR(12) | yes |
| duration_ms | INTEGER | no |
| storage_key | VARCHAR | no |
| id | UUID | yes |
| created_at | TIMESTAMP | yes |
| updated_at | TIMESTAMP | yes |

- Primary key · id
- Foreign key · (playable_id) → playables (id), delete RESTRICT
- Unique · playable_id, version
- Check · `duration_ms IS NULL OR duration_ms > 0`
- Check · `status::text <> 'ready'::text OR duration_ms IS NOT NULL AND storage_key IS NOT NULL`
- Check · `status::text = ANY (ARRAY['draft'::character varying, 'processing'::character varying, 'ready'::character varying, 'failed'::character varying, 'retired'::character varying]::text[])`
- Check · `version > 0`

## playables

| Column | PostgreSQL type | Required |
|---|---|---|
| movie_id | UUID | no |
| movie_kind | VARCHAR(8) | no |
| episode_id | UUID | no |
| id | UUID | yes |
| created_at | TIMESTAMP | yes |
| updated_at | TIMESTAMP | yes |

- Primary key · id
- Foreign key · (episode_id) → episodes (id), delete RESTRICT
- Foreign key · (movie_id, movie_kind) → titles (id, kind), delete RESTRICT
- Unique · episode_id
- Unique · movie_id
- Check · `movie_id IS NOT NULL AND movie_kind IS NOT NULL AND movie_kind::text = 'movie'::text AND episode_id IS NULL OR movie_id IS NULL AND movie_kind IS NULL AND episode_id IS NOT NULL`

## seasons

| Column | PostgreSQL type | Required |
|---|---|---|
| title_id | UUID | yes |
| title_kind | VARCHAR(8) | yes |
| number | INTEGER | yes |
| name | VARCHAR(180) | yes |
| id | UUID | yes |
| created_at | TIMESTAMP | yes |
| updated_at | TIMESTAMP | yes |

- Primary key · id
- Foreign key · (title_id, title_kind) → titles (id, kind), delete RESTRICT
- Unique · title_id, number
- Check · `title_kind::text = ANY (ARRAY['series'::character varying, 'tv'::character varying]::text[])`
- Check · `number > 0`

## subtitle_tracks

| Column | PostgreSQL type | Required |
|---|---|---|
| format | VARCHAR(16) | yes |
| asset_id | UUID | yes |
| language | VARCHAR(48) | yes |
| track_number | INTEGER | yes |
| storage_key | VARCHAR | no |
| id | UUID | yes |
| created_at | TIMESTAMP | yes |
| updated_at | TIMESTAMP | yes |

- Primary key · id
- Foreign key · (asset_id) → media_assets (id), delete CASCADE
- Foreign key · (language) → languages (slug), delete RESTRICT
- Unique · asset_id, track_number
- Check · `track_number >= 0`

## title_countries

| Column | PostgreSQL type | Required |
|---|---|---|
| title_id | UUID | yes |
| country | VARCHAR(48) | yes |

- Primary key · title_id, country
- Foreign key · (country) → countries (slug), delete RESTRICT
- Foreign key · (title_id) → titles (id), delete CASCADE

## title_genres

| Column | PostgreSQL type | Required |
|---|---|---|
| title_id | UUID | yes |
| genre | VARCHAR(48) | yes |

- Primary key · title_id, genre
- Foreign key · (genre) → genres (slug), delete RESTRICT
- Foreign key · (title_id) → titles (id), delete CASCADE
- Index · ix_title_genres_genre_title (genre, title_id)

## titles

| Column | PostgreSQL type | Required |
|---|---|---|
| slug | VARCHAR(100) | yes |
| name | VARCHAR(180) | yes |
| synopsis | VARCHAR | yes |
| kind | VARCHAR(8) | yes |
| industry | VARCHAR(48) | yes |
| original_language | VARCHAR(48) | yes |
| classification | VARCHAR(48) | yes |
| release_year | INTEGER | yes |
| duration_ms | INTEGER | no |
| poster | VARCHAR | yes |
| backdrop | VARCHAR | yes |
| rating | NUMERIC(3, 1) | yes |
| popularity | INTEGER | yes |
| added_on | DATE | yes |
| id | UUID | yes |
| created_at | TIMESTAMP | yes |
| updated_at | TIMESTAMP | yes |

- Primary key · id
- Foreign key · (classification) → classifications (slug), delete RESTRICT
- Foreign key · (industry) → industries (slug), delete RESTRICT
- Foreign key · (original_language) → languages (slug), delete RESTRICT
- Unique · id, kind
- Unique · slug
- Check · `duration_ms IS NULL OR duration_ms > 0`
- Check · `kind::text = ANY (ARRAY['movie'::character varying, 'series'::character varying, 'tv'::character varying]::text[])`
- Check · `popularity >= 0`
- Check · `rating >= 0::numeric AND rating <= 10::numeric`
- Check · `release_year >= 1888 AND release_year <= 2200`
- Index · ix_titles_industry (industry)
- Index · ix_titles_kind (kind)
- Index · ix_titles_original_language (original_language)
- Index · ix_titles_recent (added_on, id)
- Index · ix_titles_release_year (release_year)

## Identity extension · 0002_identity

- roles · slug varchar(16) primary key with CHECK user or admin.
- users · UUID primary key, unique canonical email varchar(254), display name
  varchar(80), password hash varchar(255), role varchar(16) FK to roles
  (RESTRICT), status varchar(16) with active/disabled check, UTC created,
  updated and nullable last login timestamps. Email and display name
  have canonical form and nonblank checks.
- login_sessions · UUID primary key, user UUID FK (CASCADE), unique
  32-byte token digest, UTC created, updated, last-active, absolute
  expiration and nullable revoked timestamps. Timestamp checks enforce
  expiration after creation and activity/revocation at or after creation.
  Indexes cover owner, absolute expiration and last activity plus ID.

## P1.4 catalogue visibility · 0003_public_catalogue

| Table | Added column | Definition |
|---|---|---|
| titles | published | boolean NOT NULL DEFAULT false |
| episodes | synopsis | nullable varchar |
| episodes | duration_ms | nullable integer with CHECK value is null or greater than zero |

No existing table keys or indexes changed. Downgrade removes these
columns and the new duration check. Preserve a backup before downgrading
a database with publication changes or populated episode metadata.

## P1.5 ownership

Each media source references one playable. A local source associates an
asset using both asset ID and playable ID so that ownership is enforced
by PostgreSQL. External sources carry a provider and reference. Source
fingerprints make repeated registration deterministic within a playable.
Playback sessions reference a source and the login/user pair through a
composite foreign key. Deleting a login removes dependent
playback sessions. Sources with dependent sessions cannot be deleted. Registry timestamps and rights expiration allow selection
to fail closed.

### P3.1 private watch-party rooms

Migration `0010_watch_rooms` adds `watch_rooms` and `watch_room_members`.
A room references its host user and playable, with an expiration and
optional closure timestamp. Only the SHA-256 digest of the random
invitation is stored. The membership primary key is `(room_id, user_id)`.
Deleting a parent user, room or playable cascades through its dependent
room records. Room updates use PostgreSQL row locks for membership and
capacity enforcement. Presence leases remain in Redis.

### P3.3 room collaboration

Migration `0012_room_collaboration` adds expiring invitation metadata and
a chat revision to rooms. Member rows store removal timestamps and a
random access ID that binds WebSockets to a specific membership. Room chat
uses ordered message IDs, a per-room viewer/target preference key, and a
message/reporter key. Deleting a message cascades its reports. Existing
open invitations expire at the earlier of room expiry or 30 minutes from
upgrade. Downgrading deletes removed memberships before dropping their
removal flags.

### P4.1 live channels

Migration `0013_live_channels` adds `live_channels` and `live_broadcasts`.
Channel slugs are unique. Broadcasts reference their channel and track
state, rights note, publish expiration, credential digest, claim time
and worker heartbeat. A partial unique index reserves a single scheduled
or live slot. Revocation clears the digest and closes the broadcast.
Keys and direct publication URLs are absent from catalogue and audit data.

### P4.3 Guide and replay lifecycle

Migration `0014_live_guide_replay` adds `live_programs` with a channel
foreign key, indexed start time and a positive-duration constraint.
Schedule writes serialize on their channel row to enforce non-overlap.
Existing broadcasts default to archive disabled. Archive expiry and the
optional ingestion-job foreign key track retention and approval without
storing recording contents in PostgreSQL.
