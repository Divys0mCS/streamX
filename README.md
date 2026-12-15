# Streaming Platform — engineering handoff

Working title: Streaming Platform (rename later). Status: design only, no application code included. This package is an initial repository specification, not an implementation.

## Goal
Learn and build an OTT-style web platform for authorized movies, series and live channels, with HTTP-based adaptive media delivery and independent WebSocket real-time controls.

## Start here
1. Copy this package's `AGENTS.md`, `README.md`, and `docs/` into a new local project directory. If the directory already contains a repository, merge carefully instead of overwriting its files.
2. Open that directory in Codex and paste `START_CODEX.md` (included in this package). The first authorized milestone is P0.1 only.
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

All milestones are proposed, not completed. Do not store video blobs in PostgreSQL. Never use a copyrighted test movie unless explicit authorization exists; generated synthetic videos are preferred. Keep infrastructure local by default.
