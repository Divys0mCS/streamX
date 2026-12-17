"""Bounded anonymous reads. Correlated metadata never multiplies title rows."""

from typing import Any
from uuid import UUID

from sqlalchemy import Select, Table, exists, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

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
    declared_audio,
    declared_subtitles,
    title_countries,
    title_genres,
)
from ..media.resolver import available_playable
from .schemas import Filters, ReferenceItem

REFERENCES = {
    "genres": Genre,
    "industries": Industry,
    "languages": Language,
    "countries": Country,
}


def related(table: Table, field: str, values: list[str]) -> ColumnElement[bool]:
    return exists(
        select(1).where(table.c.title_id == Title.id, table.c[field].in_(values))
    )


def reference_errors(db: Session, filters: Filters) -> bool:
    expected = [
        (Genre.slug, filters.genre_list),
        (Industry.slug, [filters.industry] if filters.industry else []),
        (Country.slug, [filters.country] if filters.country else []),
        (
            Language.slug,
            list(
                {
                    value
                    for value in (filters.language, filters.audio, filters.subtitles)
                    if value
                }
            ),
        ),
    ]
    statements = [
        select(func.count()).where(column.in_(values)).scalar_subquery() == len(values)
        for column, values in expected
        if values
    ]
    return bool(statements and not all(db.execute(select(*statements)).one()))


def escaped(word: str) -> str:
    return (
        "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    )


def predicates(filters: Filters) -> list[ColumnElement[bool]]:
    terms: list[ColumnElement[bool]] = [Title.published.is_(True)]
    for column, value in (
        (Title.industry, filters.industry),
        (Title.kind, filters.type),
        (Title.original_language, filters.language),
        (Title.release_year, filters.year),
    ):
        if value is not None:
            terms.append(column == value)
    for table, field, values in (
        (title_genres, "genre", filters.genre_list),
        (title_countries, "country", [filters.country] if filters.country else []),
        (declared_audio, "language", [filters.audio] if filters.audio else []),
        (
            declared_subtitles,
            "language",
            [filters.subtitles] if filters.subtitles else [],
        ),
    ):
        if values:
            terms.append(related(table, field, values))
    if filters.from_year is not None:
        terms.append(Title.release_year >= filters.from_year)
    if filters.to_year is not None:
        terms.append(Title.release_year <= filters.to_year)
    for word in (filters.q or "").split():
        pattern = escaped(word)
        terms.append(
            or_(
                Title.name.ilike(pattern, escape="\\"),
                Title.synopsis.ilike(pattern, escape="\\"),
                exists(
                    select(1).where(
                        Industry.slug == Title.industry,
                        Industry.name.ilike(pattern, escape="\\"),
                    )
                ),
                exists(
                    select(1).where(
                        Language.slug == Title.original_language,
                        Language.name.ilike(pattern, escape="\\"),
                    )
                ),
                exists(
                    select(1)
                    .select_from(
                        title_genres.join(Genre, title_genres.c.genre == Genre.slug)
                    )
                    .where(
                        title_genres.c.title_id == Title.id,
                        Genre.name.ilike(pattern, escape="\\"),
                    )
                ),
            )
        )
    return terms


def projection() -> Select[Any]:
    from sqlalchemy.dialects.postgresql import aggregate_order_by

    def values(table: Table, field: str) -> Any:
        column = table.c[field]
        return (
            select(func.array_agg(aggregate_order_by(column, column)))
            .where(table.c.title_id == Title.id)
            .scalar_subquery()
        )

    return select(
        available_playable(Playable.movie_id == Title.id).label("playable_id"),
        Title.id,
        Title.slug,
        Title.name.label("title"),
        Title.synopsis.label("description"),
        Title.kind.label("type"),
        Title.industry,
        Title.original_language.label("language"),
        Title.release_year.label("year"),
        Title.duration_ms,
        Classification.name.label("classification"),
        Title.poster,
        Title.backdrop,
        values(title_genres, "genre").label("genres"),
        values(title_countries, "country").label("countries"),
        values(declared_audio, "language").label("audio"),
        values(declared_subtitles, "language").label("subtitles"),
    ).join(Classification, Classification.slug == Title.classification)


def page_query(filters: Filters, terms: list[ColumnElement[bool]]) -> Select[Any]:
    order: dict[str, ColumnElement[Any]] = {
        "popular": Title.popularity.desc(),
        "added": Title.added_on.desc(),
        "latest": Title.release_year.desc(),
        "oldest": Title.release_year.asc(),
        "rated": Title.rating.desc(),
        "az": func.lower(Title.name).asc(),
        "za": func.lower(Title.name).desc(),
    }
    return (
        projection()
        .where(*terms)
        .order_by(order[filters.sort], func.lower(Title.name), Title.id)
        .limit(filters.page_size)
        .offset((filters.page - 1) * filters.page_size)
    )


def references(db: Session, category: str) -> list[ReferenceItem]:
    table = REFERENCES[category].__table__
    return [
        ReferenceItem(slug=slug, name=name)
        for slug, name in db.execute(
            select(table.c.slug, table.c.name)
            .order_by(table.c.name, table.c.slug)
            .limit(500)
        )
    ]


def title_id(db: Session, slug: str) -> UUID | None:
    return db.scalar(
        select(Title.id).where(
            Title.slug == slug,
            Title.published.is_(True),
            Title.kind.in_(["series", "tv"]),
        )
    )


def seasons(db: Session, slug: str, page: int) -> list[Season] | None:
    parent = title_id(db, slug)
    if parent is None:
        return None
    return list(
        db.scalars(
            select(Season)
            .join(Title, Title.id == Season.title_id)
            .where(Season.title_id == parent, Title.published.is_(True))
            .order_by(Season.number)
            .limit(50)
            .offset((page - 1) * 50)
        )
    )


def episodes(
    db: Session, season_id: UUID, slug: str | None, page: int
) -> list[tuple[Episode, UUID | None]] | None:
    parent = (
        select(Season.id)
        .join(Title, Title.id == Season.title_id)
        .where(Season.id == season_id, Title.published.is_(True))
    )
    if slug is not None:
        parent = parent.where(Title.slug == slug)
    if db.scalar(parent) is None:
        return None
    query = (
        select(Episode, available_playable(Playable.episode_id == Episode.id))
        .where(Episode.season_id.in_(parent))
        .order_by(Episode.number)
        .limit(50)
        .offset((page - 1) * 50)
    )
    return [(row[0], row[1]) for row in db.execute(query)]
