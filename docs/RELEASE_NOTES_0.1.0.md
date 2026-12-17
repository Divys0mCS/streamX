# streamX v0.1.0 release candidate

This candidate is for a single-host development and demonstration environment.
Use synthetic or explicitly authorized media.

## Included

- Registration, login, profile management and session revocation.
- Bollywood, Hollywood, Web Series and TV Shows catalogues with search,
  filters, sorting and pagination.
- Authenticated movie and episode playback through local MP4 ranges and
  single-rendition HLS. An independent loopback origin demonstrates approved
  remote MP4 and HLS. The player supports bounded session renewal.
- Private watchlists, viewing history, resume, start over and completion.

## Setup and recovery

See [Compose startup](LOCAL_DEVELOPMENT.md#phase-1-release-startup-with-compose)
and [media registration](MEDIA_DELIVERY.md). Apply migrations and seed
PostgreSQL before starting the web service. The API uses a read-only media
mount. Back up the database and the authorized media store separately.
If the build network uses a private CA, use the optional build-only trust
configuration with your verified CA bundle.

## Validation and limits

P1.7 merged with passing hosted checks. The release candidate was verified
locally on Linux with the exact CI quality commands and production build,
plus the PostgreSQL API suite and Chromium workflows. See
[progress](PROGRESS.md) for the final results.

Compose publishes loopback services and does not provide a production TLS
edge. The independent remote provider is restricted to the synthetic lab.
Local session revocation cannot retract buffered bytes or revoke a remote
provider URL. Page-exit progress is best effort. The checked dependency
advisories do not cover container OS packages. Windows commands are
documented and remain unverified. Hosted CI for the candidate is pending
publication for review.
