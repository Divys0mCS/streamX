# streamX v0.4.0 release candidate

Phase 4 adds administrator-managed live channels, single-use RTMP publishing
credentials, protected rolling HLS, a timezone-aware program guide, bounded
DVR and optional replay approval. Existing VOD and watch parties remain
separate from live broadcasts.

## Upgrade

Back up PostgreSQL and private media, then run
`uv run alembic upgrade head` in `apps/api`. The schema head is
`0014_live_guide_replay`. Use the database, processing and live Compose
profiles. Keep the RTMP endpoint bound to loopback for synthetic testing.
See the [local development guide](LOCAL_DEVELOPMENT.md#p43-guide-dvr-and-replay).

## Operational limits

One encoder permits one active broadcast. Adaptive 240p/360p encoding is
opt-in. A restarted publisher needs a new broadcast and credential. DVR
seeking is limited to retained segments. Private replay excerpts expire
after 24 hours and require separate VOD rights approval. Approved replay
bytes follow the VOD storage lifecycle.

Prior P4.2 loopback Chromium measured 8.34 seconds to playback, about
6.33 seconds of publisher-to-playhead latency and 580 ms recovery after
viewer connectivity returned. In a separate synthetic encoder test,
retained output was 2.02 MB for 360p and 3.04 MB for adaptive 240p/360p.
These measurements predate P4.3 and do not establish production capacity.
Production RTMPS, WSS, Safari and production S3 remain unverified.
