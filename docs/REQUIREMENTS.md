# Requirements

## Functional scope by milestone
| ID | Requirement | Phase |
|---|---|---|
| F01 | Register/login/logout, session lifecycle, viewer/admin roles | 1 |
| F02 | Browse/search/filter movie and series titles with metadata; seasons and episode ordering | 1 |
| F03 | Authorized MP4/HLS playback; play/pause/seek/volume/fullscreen; loading/error states; subtitles if supplied | 1 |
| F04 | Watchlist, continue watching, persistent resume position per playable item | 1 |
| F05 | Admin CRUD for titles, seasons, episodes and registered local media, with unpublished/draft status | 1 |
| F06 | Automated ingest, validation, encoding, packaging, job status, retry, thumbnails and captions | 2 |
| F07 | Private watch rooms, host controls, membership, synchronized playback, presence and reconnect | 3 |
| F08 | Optional room chat with moderation and limits | 3 |
| F09 | Live channels, authorized ingest, live playback, schedule, bounded replay/DVR | 4 |
| F10 | CDN, replicas, distributed cache and measured observability | 5 |
| F11 | Operational security, recovery drills, optional licensed DRM, release readiness | 6 |

## Nonfunctional requirements
- Local-first: reproducible on developer machine; no paid account or external service required for P0/P1. Provide lightweight commands and diagnostics. Keep memory and disk footprint reasonable; use short synthetic video assets.
- Maintainability: modular architecture, consistent naming, typed requests, migration history, explicit boundaries and ADRs. APIs versioned; WS events versioned separately.
- Security: authorization checks for every protected operation and media resource, least privilege, bounded requests, safe secrets, no third-party stream extraction. See SECURITY.
- Reliability: graceful invalid/expired sessions, missing files, malformed media, reconnects, failed jobs and partial failure. Never publish unfinished assets.
- Accessibility: keyboard controls, visible focus, labeled buttons, contrast, caption support for supplied tracks and accessible errors. No autoplay with sound by default.
- Privacy: minimize personal data and logs; no third-party trackers by default. Users can remove watchlist entries; later retention/delete/export policies documented before deployment. No public chat or direct messaging by default.
- Performance: establish baselines on declared hardware/network, then set measurable budgets; initial local targets are illustrative: catalogue p95 <= 500 ms on small seeded dataset, first frame <= 3 s for small local fixture, resume position within 2 s after a successful saved checkpoint. Measure rather than promise. P3 target: steady-state drift <= 1 s on two local clients under controlled conditions; record limitations. Production SLOs TBD after load profile.
- Compatibility: current tested desktop browsers; document HLS native vs MSE fallback. Future mobile/TV clients are not Phase 1 deliverables.

## Non-goals
No unauthorized content sources, scraping paywalled services, bypassing DRM, sharing protected streams, real payment system, recommendation ML, mobile/TV native apps, custom DRM, public user-generated upload, peer-to-peer distribution, or production-scale promises in MVP. No content acquisition service. Use generated fixtures or rights-cleared assets only. Branding is a placeholder; no copied Netflix branding or assets.
