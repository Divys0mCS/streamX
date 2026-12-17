# Hybrid media sources

P1.5 keeps the PostgreSQL catalogue independent of media delivery. A published
title can exist without playback. A playable already belongs to a movie or
episode. Multiple sources can belong to that playable. Locally managed sources
point to a ready versioned asset through a composite ownership constraint.
Direct remote references and official destinations have no local asset.

| Source | P1.5 behavior |
|---|---|
| `local_mp4` | Private storage, authorized progressive HTTP delivery |
| `remote_mp4` | Native browser playback from the opted-in synthetic loopback provider |
| `local_hls`, `remote_hls` | Reserved for a later HLS implementation |
| `external_embed` | Reserved pending provider capability and security review |
| `official_link` | External navigation with independently approved HTTPS origin |

MP4 exposes direct playback, seek, playback speed, fullscreen and playback
events through the native player where supported. Quality selection, integrated
track controls, subtitles, resume and watch-party support default to false.
Reserved and external navigation types advertise no player capabilities.

The resolver filters publication, authorization, verification, readiness and
policy, then ranks by ascending priority and a stable source identifier.
Catalogue responses check registry state without contacting a remote origin.
Playback creation additionally checks the local object. All protected delivery
requests recheck session and source policy. An origin outage or missing object
can therefore change the result between browsing and playing.

The web tier uses the existing same-origin authentication boundary. A narrowly
scoped relay streams only the configured API's playback endpoints. Direct
remote playback bypasses this relay. The remote URL is useful independently
of the streamX login. Production remote enrollment would require provider
review, a browser-compatible origin, HTTPS, byte ranges, a CORS policy for
credentialless playback and an assessment of provider-side access controls.

Object storage can implement the same storage boundary later. Private signed
object access and CDN caching require a separate authorization and cache design.
For Phase 2 metadata imports, map provider plus entity type plus external ID
to stable internal title, season and episode identifiers. Enforce uniqueness
across that tuple, retain refresh timestamps and artwork attribution, normalize
genres, and curate industry independently of language or country. TMDB can
supply metadata and artwork under its terms. Playback sources require a
separate registration and permission review.

## P1.6 HLS extension

`local_hls` and the synthetic `remote_hls` provider are now active for
single-rendition VOD. A derivative inherits provenance from an eligible
MP4 source for the same playable and is rechecked against that parent.
The local HLS derivative shares its parent's asset ownership. Protected
requests expose only the verified media playlist and its listed segments.
See [registration and playback](MEDIA_DELIVERY.md#p16-single-rendition-hls).
