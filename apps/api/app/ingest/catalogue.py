"""Import provider metadata into the existing private catalogue."""

import re
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import Table, delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from ..auth.security import AuthError
from ..db.models import (
    Classification,
    Country,
    Episode,
    Genre,
    Industry,
    Language,
    Playable,
    Season,
    Title,
    title_countries,
    title_genres,
)
from . import tmdb
from .models import ImportedMetadata


def invalid(message: str = "Provider metadata is invalid.") -> AuthError:
    return AuthError(422, "INVALID_METADATA", message)


def provider_uuid(*parts: object) -> UUID:
    return uuid5(
        NAMESPACE_URL, "https://www.themoviedb.org/" + "/".join(map(str, parts))
    )


def reference(
    db: Session,
    model: type[Country] | type[Genre] | type[Language] | type[Classification],
    name: str,
    fallback: str = "",
) -> str:
    name = name.strip()[:80]
    key = (
        re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48].rstrip("-") or fallback
    )
    if not key or not name:
        raise invalid()
    db.execute(insert(model).values(slug=key, name=name).on_conflict_do_nothing())
    result = db.scalar(select(model.slug).where(model.slug == key))
    if result is None:
        result = db.scalar(select(model.slug).where(model.name == name))
    if result is None:
        raise invalid()
    return result


def relations(
    db: Session, table: Table, column: str, title: UUID, values: set[str]
) -> None:
    db.execute(delete(table).where(table.c.title_id == title))
    if values:
        db.execute(
            insert(table), [{"title_id": title, column: v} for v in sorted(values)]
        )


def minutes(raw: object) -> int | None:
    return raw * 60000 if type(raw) is int and 0 < raw <= 1440 else None


def episodes(db: Session, title: Title, seasons: list[tmdb.JSON]) -> None:
    for data in seasons:
        number, identifier = data.get("season_number"), data.get("id")
        if (
            type(number) is not int
            or type(identifier) is not int
            or not 1 <= number <= 999
        ):
            raise invalid()
        key = provider_uuid("season", identifier)
        db.merge(
            Season(
                id=key,
                title_id=title.id,
                title_kind=title.kind,
                number=number,
                name=str(data.get("name") or f"Season {number}")[:180],
            )
        )
        db.flush()
        for row in tmdb.entries(data.get("episodes"), 250):
            episode, episode_id = row.get("episode_number"), row.get("id")
            if (
                type(episode) is not int
                or type(episode_id) is not int
                or not 1 <= episode <= 10000
            ):
                raise invalid()
            identifier_uuid = provider_uuid("episode", episode_id)
            db.merge(
                Episode(
                    id=identifier_uuid,
                    season_id=key,
                    number=episode,
                    name=str(row.get("name") or f"Episode {episode}")[:180],
                    synopsis=str(row.get("overview") or "")[:8000],
                    duration_ms=minutes(row.get("runtime")),
                )
            )
            db.flush()
            db.execute(
                insert(Playable)
                .values(
                    id=provider_uuid("playable", identifier_uuid),
                    episode_id=identifier_uuid,
                )
                .on_conflict_do_nothing()
            )


def import_title(
    db: Session,
    kind: tmdb.Kind,
    identifier: int,
    industry: str,
    region: str,
    data: tmdb.JSON,
    seasons: list[tmdb.JSON],
) -> Title:
    if db.get(Industry, industry) is None:
        raise invalid("Select a supported explicit industry.")
    name = str(data.get("title") or data.get("name") or "").strip()
    release = str(data.get("release_date") or data.get("first_air_date") or "")
    try:
        year = date.fromisoformat(release).year
        rating = Decimal(str(data.get("vote_average") or 0)).quantize(Decimal("0.1"))
        popularity = min(2_000_000_000, max(0, int(float(data.get("popularity") or 0))))
        if (
            not name
            or not 1888 <= year <= 2200
            or not rating.is_finite()
            or not 0 <= rating <= 10
        ):
            raise ValueError()
    except (ValueError, InvalidOperation, OverflowError):
        raise invalid(
            "A title, valid release date and numeric rating are required."
        ) from None
    key = provider_uuid(kind, identifier)
    # Serialize refreshes, including the first import for which there is no row yet.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": str(key)})
    record = db.get(ImportedMetadata, (kind, identifier))
    title = db.get(Title, record.title_id) if record else None
    language_code = str(data.get("original_language") or "und")
    known = {
        "en": "English",
        "hi": "Hindi",
        "ko": "Korean",
        "ta": "Tamil",
        "te": "Telugu",
        "es": "Spanish",
        "ja": "Japanese",
        "fr": "French",
        "und": "Unknown",
    }
    spoken = next(
        (
            row.get("english_name")
            for row in tmdb.entries(data.get("spoken_languages"), 60)
            if row.get("iso_639_1") == language_code and row.get("english_name")
        ),
        None,
    )
    language = reference(
        db,
        Language,
        str(spoken or known.get(language_code) or f"Language {language_code}"),
    )
    if title is None:
        title = Title(
            id=key,
            slug=f"tmdb-{kind}-{identifier}",
            kind="movie" if kind == "movie" else "series",
            added_on=date.today(),
            published=False,
            classification=reference(db, Classification, "Unrated"),
        )
        db.add(title)
    title.name = name[:180]
    title.synopsis = str(data.get("overview") or "")[:8000]
    title.industry = industry
    title.original_language = language
    title.release_year = year
    title.duration_ms = minutes(data.get("runtime"))
    title.poster = tmdb.image(data.get("poster_path"), "w500")
    title.backdrop = tmdb.image(data.get("backdrop_path"), "w1280")
    title.rating = rating
    title.popularity = popularity
    db.flush()
    relations(
        db,
        title_genres,
        "genre",
        title.id,
        {
            reference(db, Genre, row["name"])
            for row in tmdb.entries(data.get("genres"), 40)
            if isinstance(row.get("name"), str) and row["name"].strip()
        },
    )
    relations(
        db,
        title_countries,
        "country",
        title.id,
        {
            reference(db, Country, row["name"])
            for row in tmdb.entries(data.get("production_countries"), 40)
            if isinstance(row.get("name"), str) and row["name"].strip()
        },
    )
    if kind == "movie":
        db.execute(
            insert(Playable)
            .values(
                id=provider_uuid("playable", title.id),
                movie_id=title.id,
                movie_kind="movie",
            )
            .on_conflict_do_nothing()
        )
    else:
        episodes(db, title, seasons)
    if record is None:
        record = ImportedMetadata(kind=kind, provider_id=identifier, title_id=title.id)
        db.add(record)
    supplement = tmdb.supplemental(data, region)
    # Refresh one region at a time without erasing earlier verified availability.
    previous = record.details or {}
    regions = previous.get("availability")
    availability = dict(regions) if isinstance(regions, dict) else {}
    availability[region] = supplement.pop("providers")
    supplement["availability"] = availability
    supplement["language_code"] = language_code
    record.details = supplement
    record.refreshed_at = datetime.now(UTC)
    return title
