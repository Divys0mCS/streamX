# streamX v0.2.0 release candidate

Phase 2 adds an administrator workflow for authorized content. Operators can
import TMDB metadata, review provenance, publish catalogue entries and upload
media to local or private S3-compatible storage. Imports start private.
Provider availability is informational. Playback requires a separately
authorized source.

Redis Streams distributes processing jobs. PostgreSQL tracks job status and
fences publication after cancellation or lease loss. Opted-in jobs create
aligned, validated video renditions up to the source resolution and package
them as private HLS. New playback sessions can use adaptive quality, manual
quality selection, alternate audio and supported text subtitles. Existing MP4,
single-rendition HLS, accounts, watchlists and viewing history remain supported.

## Upgrade

Back up PostgreSQL and the private media store separately. Apply
`uv run alembic upgrade head` from `apps/api` before restarting the API, web
app and workers. Migration `0009_adaptive_playback` adds a nullable package
reference to playback sessions. Follow the [local setup](LOCAL_DEVELOPMENT.md#p24-adaptive-hls)
and retain staged inputs for jobs that may require retry. S3 worker
credentials need read, write, list and delete access scoped to the private
media prefixes for publication and abandoned-attempt cleanup.

Earlier rendition sets have no adaptive package. Existing sources continue
using their registered MP4 or single-rendition HLS path. Resubmit the
authorized specimen with transcoding enabled to create an adaptive package.

## Validation and limits

See the [checkpoint results](PROGRESS.md#p24-adaptive-hls). Chromium verified
adaptive playback, manual and automatic switching, alternate audio and
WebVTT cues. Native Safari playback and its track controls remain unverified.
S3-compatible tests used Moto. Production S3 behavior and live TMDB imports
remain unverified. Private storage and PostgreSQL use separate durability
boundaries. The rendition journal reconciles abandoned package attempts.
A crash during the original upload handoff can still leave unreferenced
private objects that require operator reconciliation.
