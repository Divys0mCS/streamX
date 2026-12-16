"""Refresh the local fictional catalogue with a single transaction."""

import json
import os
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import Table, delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql.selectable import FromClause

from .models import (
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
from .session import engine_for, transaction


def fixture_uuid(key: str) -> UUID:
    return uuid5(NAMESPACE_URL, "urn:streamx:catalogue:v1:" + key)


def load_fixtures() -> dict[str, Any]:
    return dict(
        json.loads(
            Path(__file__)
            .with_name("catalogue_fixtures.json")
            .read_text(encoding="utf-8")
        )
    )


def upsert(
    session: Session, table: FromClause, key: str, values: dict[str, Any]
) -> None:
    assert isinstance(table, Table)
    statement = insert(table).values(**values)
    updates: dict[str, Any] = {
        k: statement.excluded[k] for k in values if k not in (key, "published")
    }
    if "updated_at" in table.c:
        from sqlalchemy import func

        updates["updated_at"] = func.now()
        changed = any_changed(table, statement, values, key)
    else:
        changed = None
    session.execute(
        statement.on_conflict_do_update(
            index_elements=[table.c[key]], set_=updates, where=changed
        )
    )


def any_changed(table: Table, statement: Any, values: dict[str, Any], key: str) -> Any:
    from sqlalchemy import or_

    return or_(
        *(
            table.c[k].is_distinct_from(statement.excluded[k])
            for k in values
            if k not in (key, "published")
        )
    )


def replace_relationships(
    session: Session, table: Table, title_id: UUID, field: str, values: list[str]
) -> None:
    session.execute(
        delete(table).where(table.c.title_id == title_id, table.c[field].not_in(values))
    )
    if values:
        session.execute(
            insert(table)
            .values([{"title_id": title_id, field: value} for value in values])
            .on_conflict_do_nothing()
        )


def seed(session: Session) -> None:
    source = load_fixtures()
    titles = source["titles"]
    labels = source["labels"]
    for ref in source["genres"]:
        upsert(session, Genre.__table__, "slug", ref)
    for model, slugs in (
        (Industry, {t["industry"] for t in titles}),
        (Country, {t["country"] for t in titles}),
        (
            Language,
            {
                language
                for t in titles
                for language in [t["language"], *t["audio"], *t["subtitles"]]
            },
        ),
    ):
        for slug in sorted(slugs):
            upsert(
                session,
                model.__table__,
                "slug",
                {"slug": slug, "name": labels.get(slug, slug.capitalize())},
            )
    upsert(
        session,
        Classification.__table__,
        "slug",
        {"slug": "unrated-fixture", "name": "Unrated fixture"},
    )
    for row in titles:
        title_id = fixture_uuid(row["id"])
        upsert(
            session,
            Title.__table__,
            "id",
            {
                "id": title_id,
                "name": row["title"],
                "slug": row["slug"],
                "synopsis": row["description"],
                "industry": row["industry"],
                "kind": row["type"],
                "original_language": row["language"],
                "classification": "unrated-fixture",
                "release_year": row["year"],
                "duration_ms": row["minutes"] * 60_000 if "minutes" in row else None,
                "poster": row["poster"],
                "backdrop": row["backdrop"],
                "rating": Decimal(str(row["rating"])),
                "popularity": row["popularity"],
                "added_on": date.fromisoformat(row["added"]),
                "published": True,
            },
        )
        for table, field, values in (
            (title_genres, "genre", row["genres"]),
            (title_countries, "country", [row["country"]]),
            (declared_audio, "language", row["audio"]),
            (declared_subtitles, "language", row["subtitles"]),
        ):
            replace_relationships(session, table, title_id, field, values)
        owner = {"movie_id": title_id, "movie_kind": "movie", "episode_id": None}
        if row["type"] != "movie":
            season = fixture_uuid(row["id"] + "/season/1")
            episode = fixture_uuid(row["id"] + "/season/1/episode/1")
            upsert(
                session,
                Season.__table__,
                "id",
                {
                    "id": season,
                    "title_id": title_id,
                    "title_kind": row["type"],
                    "number": 1,
                    "name": "Season 1",
                },
            )
            upsert(
                session,
                Episode.__table__,
                "id",
                {"id": episode, "season_id": season, "number": 1, "name": "Pilot"},
            )
            owner = {"movie_id": None, "movie_kind": None, "episode_id": episode}
        upsert(
            session,
            Playable.__table__,
            "id",
            {"id": fixture_uuid(row["id"] + "/playable"), **owner},
        )


def main() -> None:
    engine = engine_for(os.environ["STREAMX_DATABASE_URL"])
    try:
        with transaction(sessionmaker(engine)) as session:
            seed(session)
    finally:
        engine.dispose()
    print("Fictional catalogue seed committed.")


if __name__ == "__main__":
    main()
