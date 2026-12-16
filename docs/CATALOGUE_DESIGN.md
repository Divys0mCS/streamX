# Catalogue design

P1.1 has fourteen deterministic fictional entries in the TypeScript
fixture adapter. Popularity, rating, added date and classification are
fixture values. Card headings and sample episodes are preview metadata.
Bollywood and Hollywood are separate film scopes, and web series and
TV shows have separate formats and routes. Original language, audio
tracks, subtitle tracks, country and industry are independent. Signal
Beyond is Hollywood and English-original with Hindi dubbed audio. Tamil
and Korean sample entries demonstrate that the contract can grow.

Genres are stable lower-case slugs for Action, Adventure, Animation,
Comedy, Crime, Documentary, Drama, Family, Fantasy, History, Horror,
Mystery, Romance, Science Fiction, Thriller, War, Western, Music, Sport
and Biography. Titles can have multiple genres. Selected genres are ORed;
genre, year constraints, country, industry, original language, type and
search are ANDed. The route's scope is applied first and persists on reset.

Query keys are genres (comma-separated), industry, language, year, from,
to, type, country, q and sort. Sort keys are popular, added, latest,
oldest, rated, az and za. Unknown values fall back to defaults. The
server reads the URL on navigation and refresh, and the browser history
records each change. Search matches case-insensitive words in title,
description, genre, industry and original language. A range with an
inverted lower and upper bound has no results.

P1.4 replaces fixture reads with the shared catalogue API. See
DATABASE.md for reference entities and API_SPECIFICATION.md for proposed
routes. Playback, account state and media access arrive at later gates.

P1.2 exports these same fourteen fixtures to a reviewed seed snapshot.
Stable UUIDv5 identifiers map from fixture IDs. Declared audio and
subtitle availability lives in catalogue relationships. Actual media
tracks belong to an asset. The initial seed has no media assets or
tracks. The frontend continues to read its original fixtures.

## P1.4 persistent discovery

PostgreSQL supplies all runtime catalogue sections, filters, detail pages,
season and episode records. TypeScript fixtures remain in the seed
export workflow and fixture parity tests. The client allowlists local
artwork references and renders database strings as text. Missing or
invalid artwork references receive a local placeholder.

The Bollywood and Hollywood pages always supply their movie and
industry scope. Clearing filters or entering conflicting scope in a URL
cannot override it. The general list accepts original language and
declared audio and subtitle language independently. Filter changes drop
the current page, while pagination retains sorting and filters. Unknown
URL selections normalize against references in the UI. Contradictory
year bounds display a validation message. The API rejects invalid
parameters with 422. App Router navigation owns result rendering, so
the component does not apply late client-side search responses.

A published title is discoverable without authentication. Episodes
inherit parent visibility. The media availability flag remains false.
Popularity, rating, featured picks and trending order are demonstration
editorial metadata. Continue watching and watchlist remain deferred.

The public API also allowlists local artwork references. Unsupported
or internal paths become the catalogue placeholder before serialization.
