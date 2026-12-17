"""Official TMDB v3 metadata only. No media acquisition or provider playback."""

import json
import os
import re
from typing import Any, Literal, cast
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from ..auth.security import AuthError

Kind = Literal["movie", "tv"]
Feed = Literal["search", "trending", "popular"]
JSON = dict[str, Any]
ROOT = "https://api.themoviedb.org/3"
ATTRIBUTION = "This product uses the TMDB API but is not endorsed or certified by TMDB."


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: Request, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


def request(path: str, **params: str | int) -> JSON:
    token = os.getenv("STREAMX_TMDB_TOKEN")
    if not token:
        raise AuthError(
            503, "TMDB_UNCONFIGURED", "TMDB credentials are not configured."
        )
    if os.getenv("STREAMX_TMDB_ATTRIBUTION_READY") != "1":
        raise AuthError(
            503,
            "TMDB_ATTRIBUTION_REQUIRED",
            "Configure TMDB attribution before enabling live requests.",
        )
    try:
        target = Request(
            ROOT + path + ("?" + urlencode(params) if params else ""),
            headers={"Authorization": "Bearer " + token, "Accept": "application/json"},
        )
        with build_opener(NoRedirect()).open(target, timeout=5) as reply:
            payload = reply.read(2_000_001)
            if len(payload) > 2_000_000:
                raise ValueError("Oversized metadata response")
            result = json.loads(payload)
    except HTTPError as exc:
        if exc.code == 429:
            raise AuthError(
                429, "TMDB_RATE_LIMIT", "TMDB rate limit reached. Try again later."
            ) from None
        if exc.code == 404:
            raise AuthError(404, "TMDB_NOT_FOUND", "TMDB title not found.") from None
        raise AuthError(
            502, "TMDB_UNAVAILABLE", "TMDB did not accept the request."
        ) from None
    except (OSError, URLError, ValueError):
        raise AuthError(502, "TMDB_UNAVAILABLE", "TMDB response unavailable.") from None
    if not isinstance(result, dict):
        raise AuthError(502, "TMDB_INVALID", "Invalid TMDB response.")
    return cast(JSON, result)


def entries(data: Any, limit: int) -> list[JSON]:
    return (
        [row for row in data[:limit] if isinstance(row, dict)]
        if isinstance(data, list)
        else []
    )


def image(path: Any, width: str) -> str:
    if isinstance(path, str) and re.fullmatch(
        r"/[A-Za-z0-9_-]{1,100}\.(?:jpg|png|webp)", path
    ):
        return "https://image.tmdb.org/t/p/" + width + path
    return "/art/catalogue-placeholder.svg"


def discover(kind: Kind, feed: Feed, query: str, page: int) -> JSON:
    if feed == "search":
        data = request(f"/search/{kind}", query=query, page=page, include_adult="false")
    elif feed == "popular":
        data = request(f"/{kind}/popular", page=page)
    else:
        data = request(f"/trending/{kind}/week", page=page)
    items = [
        {"id": row["id"], "name": str(row.get("title") or row.get("name") or "")[:180]}
        for row in entries(data.get("results"), 20)
        if isinstance(row.get("id"), int) and not row.get("adult")
    ]
    pages = data.get("total_pages", 1)
    return {
        "items": items,
        "page": page,
        "pages": min(500, max(1, pages)) if isinstance(pages, int) else 1,
    }


def details(
    kind: Kind, identifier: int, season_page: int
) -> tuple[JSON, list[JSON], bool]:
    data = request(
        f"/{kind}/{identifier}", append_to_response="credits,watch/providers"
    )
    if data.get("id") != identifier or data.get("adult"):
        raise AuthError(422, "TMDB_INVALID", "Title cannot be imported.")
    if kind == "movie":
        return data, [], False
    seasons = entries(data.get("seasons"), 300)
    start = (season_page - 1) * 5
    selected = [
        request(f"/tv/{identifier}/season/{n}")
        for row in seasons[start : start + 5]
        if type(n := row.get("season_number")) is int and 1 <= n <= 999
    ]
    return data, selected, start + 5 < len(seasons)


def supplemental(data: JSON, region: str) -> JSON:
    credits = data.get("credits") or {}
    providers = (data.get("watch/providers") or {}).get("results") or {}
    options = providers.get(region) or {}
    return {
        "cast": [
            {
                "id": row.get("id"),
                "name": str(row.get("name", ""))[:180],
                "character": str(row.get("character", ""))[:180],
            }
            for row in entries(credits.get("cast"), 50)
        ],
        "crew": [
            {
                "id": row.get("id"),
                "name": str(row.get("name", ""))[:180],
                "job": str(row.get("job", ""))[:180],
            }
            for row in entries(credits.get("crew"), 50)
        ],
        "provider_region": region,
        "providers": {
            mode: [
                str(row.get("provider_name", ""))[:100]
                for row in entries(options.get(mode), 24)
            ]
            for mode in ("flatrate", "rent", "buy", "free", "ads")
        },
    }
