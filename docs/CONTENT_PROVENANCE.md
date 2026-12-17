# Content provenance

An operator registers a source through the local CLI with an explicit rights
confirmation, origin, rights holder and license. Attribution can be recorded.
The registry stores permission state, verification time, and optional
expiration and territory for MP4. A reachable URL conveys no permission.
Unknown, revoked, expired, unverified and territorially restricted sources
are ineligible. Territory fails closed until geographic enforcement exists.
Keep evidence of permission and any attribution outside the public catalogue.

All milestone videos are generated moving test patterns with a visible clock
and a synthetic tone. They illustrate playback on fictional catalogue records.
No third-party movie files or metadata credentials are required.

Register approved official links with
`python -m app.media.register official_link TITLE --reference URL` plus the
rights options shown in the delivery guide. First configure the exact HTTPS
origin using `STREAMX_OFFICIAL_ORIGIN`. URLs accept a narrow host and path
format. Validation makes no server-side network request. An eligible link can
appear on the movie detail as a viewing destination without turning on Play.
Restricted official destinations and embedded players are deferred.

`python -m app.media.manage inspect SOURCE_UUID` reports registry state and
local file size when present. `python -m app.media.manage revoke SOURCE_UUID`
disables the source and invalidates future protected requests. Direct remote
URLs and bytes already buffered can remain usable. Provider-side revocation
must be handled by the provider. Identical enrollment returns the existing
source ID and preserves its existing rights state. Review changed rights
before enrolling replacement media.
