# streamX v0.3.0 release candidate

Phase 3 adds invitation-only watch parties for authorized titles. The host
controls a shared play, pause and seek timeline while each viewer keeps
their own authorized media session and player settings. Rooms support
presence, private chat, expiring invitations, participant removal,
message reports and host moderation. Automatic reconnection restores
the current authoritative state after a temporary disconnect.

## Upgrade and operation

Back up PostgreSQL and the private media store before upgrading. Apply
`uv run alembic upgrade head` from `apps/api` before restarting the API,
web and workers. The Phase 3 schema head is `0012_room_collaboration`.
Use the Compose database and processing profiles. Keep room Redis
private and point all room API instances at the same deployment.
See the [local setup guide](LOCAL_DEVELOPMENT.md#p31-private-rooms).

## Validation and limits

The [Phase 3 checkpoint](PROGRESS.md#phase-3-release-checkpoint) records
the consolidated tests, synchronization drift and recovery timings.
Loopback Chromium and a certificate-verified TLS relay were used for
transport and playback validation. Production WSS, Safari, long-haul
network conditions and production S3 remain unverified.

A disconnected host keeps ownership, and the last committed timeline
continues for connected viewers. Reconnecting clients pause locally
until their session and snapshots are verified. Pending chat and playback
commands require resubmission if their result is unknown. Expired chat
in idle rooms requires the maintenance sweep for early physical removal.
Room cleanup deletes chat when the room expires. Moderation remains
room-local.
