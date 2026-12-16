# Technology choices

| Layer | Initial choice | Later / conditional |
|---|---|---|
| Languages | Python, TypeScript | no change needed |
| Frontend | Next.js, React, Tailwind CSS | mobile/TV clients later |
| API | FastAPI, Pydantic, Uvicorn | multiple replicas after measurement |
| Database | PostgreSQL | read replicas only if needed |
| ORM/migrations | SQLAlchemy 2-style, Alembic | pool tuning |
| Auth | same-origin opaque cookie session, hashed server token | managed identity if justified |
| Password hashing | Argon2id through maintained library | reviewed configuration |
| Media processing | FFmpeg/FFprobe CLI | isolated workers |
| Video playback | HTML5 video, HLS.js (native HLS where available) | Shaka for DASH/DRM when required |
| Delivery | HTTP Range, HLS over Nginx/private origin | CDN, LL-HLS; DASH optional |
| Storage | local private filesystem | S3-compatible object store |
| Queue/state | none for P1 | Redis + durable jobs/queue P2, room state/pub-sub P3 |
| Live | local RTMP/SRT test server P0/P4 | selected maintained server/packager, optional SFU |
| Tests | pytest, frontend unit test runner, Playwright | k6 or equivalent owned-target load tests |
| Quality | Ruff, chosen Python type checker, ESLint/TypeScript | CI gates |
| Infra | native P0, Docker Compose P1, Nginx | CDN and orchestration only if justified |
| Observability | structured logs and health checks | Prometheus, Grafana, OpenTelemetry |
| Version control | Git; GitHub when approved | GitHub Actions |

Select exact supported versions after inspecting environment; pin dependencies and container tags/digests as appropriate. Prefer one Python dependency manager and one Node package manager; avoid conflicting lockfiles. Document FFmpeg build capabilities and codecs. Do not install global tools or download binaries without user approval when required; supply safe setup instructions if unavailable. No cloud API keys needed for P0. Target Windows PowerShell and Linux-compatible container workflow.

P1.1 uses Node 24, pinned Next.js 16, React 19, Tailwind 4 and TypeScript
5 in package-lock.json. The Python 3.12 API uses FastAPI, Pydantic and
Uvicorn, with pytest and Playwright in the locked development group.
Package manifests and uv.lock specify the exact versions. PostgreSQL,
SQLAlchemy and Alembic belong to subsequent database work.

P1.2 adds PostgreSQL 17.10, SQLAlchemy 2.0.51, Alembic 1.18.4 and
Psycopg 3.3.3 with its pinned binary wheel. Their project licenses are
PostgreSQL, MIT, MIT and LGPL-3.0 respectively. Psycopg's binary wheel
also includes separately licensed native libraries. Synchronous sessions
keep request and migration transaction boundaries simple.
