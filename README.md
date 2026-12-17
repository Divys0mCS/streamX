# Streaming Platform — engineering handoff

Working title: Streaming Platform (rename later). [P0.1 progressive MP4 lab](experiments/01-http-video/README.md), [P0.2 FFmpeg lab](experiments/02-ffmpeg/README.md), [P0.3 HLS lab](experiments/03-hls/README.md), [P0.4 WebSocket dashboard and protocol](experiments/04-websocket/README.md), [P0.5 synchronized watch party](experiments/05-watch-party/README.md) and [P0.6 local RTMP to live HLS](experiments/06-live-streaming/README.md) implemented and tested locally. The platform remains in design.

## Goal
Learn and build an OTT-style web platform for authorized movies, series and live channels, with HTTP-based adaptive media delivery and independent WebSocket real-time controls.

## Start here
1. Follow each lab README for its independent setup and tests.
2. Review [progress](docs/PROGRESS.md) and the original P0.1 brief in START_CODEX.md.
3. Follow the milestone gates in `docs/ROADMAP.md`. After reviewing each milestone, explicitly authorize the next one using `NEXT_MILESTONE.md`.
4. Keep generated videos, secrets, dependency directories, and runtime artifacts out of Git.

Architecture reference: https://app.eraser.io/workspace/tEzjE4J03ZMiITyEJChK?diagram=FLu0XxDPfDGWEmsadCXM&layout=canvas

The diagram is an external conceptual reference; access is not required for implementation because the relevant decisions are summarized in `docs/ARCHITECTURE.md`. Do not change its sharing settings or edit it without authorization.

## Planned layout (create incrementally, not empty scaffolding for everything)
```text
streaming-platform/
  AGENTS.md
  README.md
  docs/
  experiments/
    01-http-video/
    02-ffmpeg/
    03-hls/
    04-websocket/
    05-watch-party/
    06-live-streaming/
  backend/         # Phase 1+
  frontend/        # Phase 1+
  media/           # scripts/config; generated assets ignored
  infrastructure/  # compose and proxy config as needed
  tests/           # integration and e2e suites when needed
```

Later milestones remain proposed. Do not store video blobs in PostgreSQL. Never use a copyrighted test movie unless explicit authorization exists; generated synthetic videos are preferred. Keep infrastructure local by default.

The P1.1 application lives in apps/web and apps/api. See [local development](docs/LOCAL_DEVELOPMENT.md) and [catalogue design](docs/CATALOGUE_DESIGN.md).

P1.2 adds the local PostgreSQL catalogue schema and Alembic workflow.
See the [database design](docs/DATABASE.md) and
[local PostgreSQL setup](docs/LOCAL_DEVELOPMENT.md#p12-postgresql).

P1.3 adds local accounts, profiles and persistent sessions.
See [authentication setup and design](docs/AUTHENTICATION.md).

P1.4 uses the public FastAPI catalogue with PostgreSQL for browsing,
search and title details. Apply the latest Alembic migration and seed
a local database before starting the web app. See
[local catalogue setup](docs/LOCAL_DEVELOPMENT.md#p14-catalogue) and
[the discovery contract](docs/CATALOGUE_DESIGN.md#p14-persistent-discovery).

### P1.5 · Synthetic playback lab

The persistent catalogue can play registered, authorized MP4 sources through a
native browser player. The synthetic lab includes private local delivery and
a separate loopback media origin. Follow the [media delivery guide](docs/MEDIA_DELIVERY.md)
and the [provenance policy](docs/CONTENT_PROVENANCE.md).

### v0.1.0 local release candidate

Use the [Compose startup and recovery guide](docs/LOCAL_DEVELOPMENT.md#phase-1-release-startup-with-compose)
to run the complete Phase 1 application locally. See the
[v0.1.0 release notes](docs/RELEASE_NOTES_0.1.0.md) for scope and verification.
