"""Integration checks. Only a fresh, explicitly designated test DB is accepted."""

import json
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, insert, inspect, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.auth.models import LoginSession, Role, User  # noqa: F401
from app.db.models import (
    Base,
    Episode,
    MediaAsset,
    Playable,
    Season,
    Title,
    declared_audio,
    title_genres,
)
from app.db.seed import fixture_uuid, load_fixtures, seed
from app.db.session import database_url, engine_for, request_session, transaction
from app.main import create_app


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    raw = os.getenv("STREAMX_TEST_DATABASE_URL")
    if not raw:
        pytest.skip("Set STREAMX_TEST_DATABASE_URL to a disposable PostgreSQL database")
    url = database_url(raw)
    dev = os.getenv("STREAMX_DATABASE_URL")
    if (
        not url.database
        or not url.database.endswith("_test")
        or (dev and database_url(dev).database == url.database)
    ):
        pytest.fail("Integration tests require a separate database ending in _test")
    db = engine_for(raw)
    try:
        tables = set(inspect(db).get_table_names())
        assert tables <= {"alembic_version"}, (
            "Integration tests require an empty database"
        )
        if tables:
            with db.connect() as connection:
                assert (
                    connection.scalar(text("SELECT count(*) FROM alembic_version")) == 0
                )
        with pytest.MonkeyPatch.context() as env:
            env.setenv("STREAMX_DATABASE_URL", raw)
            cfg = Config("alembic.ini")
            with TestClient(create_app()) as client:
                response = client.get("/api/v1/ready")
                assert response.status_code == 503
                assert response.json()["database"] == "migration_required"
            command.upgrade(cfg, "head")
            try:
                command.check(cfg)
                command.downgrade(cfg, "base")
                assert set(inspect(db).get_table_names()) <= {"alembic_version"}
                command.upgrade(cfg, "head")
                command.check(cfg)
                yield db
            finally:
                command.downgrade(cfg, "base")
    finally:
        db.dispose()


@pytest.fixture(scope="module")
def seeded(engine: Engine) -> Engine:
    for _ in range(2):
        with transaction(sessionmaker(engine)) as session:
            seed(session)
    return engine


def test_migrations_and_connection(engine: Engine) -> None:
    assert set(inspect(engine).get_table_names()) == {
        *Base.metadata.tables,
        "alembic_version",
    }
    with engine.connect() as connection:
        assert (
            connection.scalar(text("SELECT version_num FROM alembic_version"))
            == "0008_private_renditions"
        )
        assert connection.scalar(text("SELECT current_database()")).endswith("_test")


def test_seed_consistency(seeded: Engine) -> None:
    with Session(seeded) as session:
        assert session.scalar(select(func.count()).select_from(Title)) == 14
        assert session.scalar(select(func.count()).select_from(Episode)) == 6
        assert session.scalar(select(func.count()).select_from(Playable)) == 14
        assert session.scalar(select(func.count()).select_from(MediaAsset)) == 0
        for row in load_fixtures()["titles"]:
            title_id = fixture_uuid(row["id"])
            title = session.get(Title, title_id)
            assert title is not None
            assert (
                title.slug,
                title.kind,
                title.industry,
                title.original_language,
                title.release_year,
                title.synopsis,
            ) == (
                row["slug"],
                row["type"],
                row["industry"],
                row["language"],
                row["year"],
                row["description"],
            )
            assert set(
                session.scalars(
                    select(title_genres.c.genre).where(
                        title_genres.c.title_id == title_id
                    )
                )
            ) == set(row["genres"])
            assert set(
                session.scalars(
                    select(declared_audio.c.language).where(
                        declared_audio.c.title_id == title_id
                    )
                )
            ) == set(row["audio"])


def test_fixture_export() -> None:
    repo = Path(__file__).resolve().parents[3]
    result = subprocess.run(
        [
            "node",
            "--input-type=module",
            "-e",
            "import {genres,key,labels,titles} from './apps/web/src/lib/catalogue.ts';"
            "console.log(JSON.stringify({genres:genres.map(name=>({slug:key(name),name})),labels,titles}));",
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    assert json.loads(result.stdout) == load_fixtures()


def test_catalogue_queries(seeded: Engine) -> None:
    with Session(seeded) as session:

        def movie_names(industry: str) -> set[str]:
            return set(
                session.scalars(
                    select(Title.slug).where(
                        Title.kind == "movie", Title.industry == industry
                    )
                )
            )

        assert movie_names("bollywood") == {
            "the-last-monsoon",
            "crimson-metro",
            "paper-kingdom",
            "midnight-raga",
        }
        assert movie_names("hollywood") == {
            "signal-beyond",
            "ember-line",
            "glass-county",
            "orbit-of-dust",
        }
        query = (
            select(Title.slug)
            .join(title_genres, Title.id == title_genres.c.title_id)
            .where(
                Title.industry == "hollywood",
                Title.original_language == "english",
                Title.release_year == 2025,
                title_genres.c.genre.in_(["mystery", "science-fiction"]),
            )
            .distinct()
        )
        assert session.scalars(query).all() == ["signal-beyond"]
        episodes = (
            select(Episode.name)
            .join(Season)
            .join(Title, Title.id == Season.title_id)
            .where(Title.slug == "the-ledger-room")
        )
        assert session.scalars(episodes).all() == ["Pilot"]


def test_transaction_commit_close_and_rollback(seeded: Engine) -> None:
    factory = sessionmaker(seeded)
    with transaction(factory) as session:
        session.execute(
            text("CREATE TEMP TABLE p12_commit_probe (id integer) ON COMMIT DROP")
        )
        session.execute(text("INSERT INTO p12_commit_probe VALUES (1)"))
    assert not session.in_transaction()
    with transaction(factory) as session:
        assert (
            session.scalar(text("SELECT to_regclass('pg_temp.p12_commit_probe')"))
            is None
        )
    with pytest.raises(RuntimeError):
        with transaction(factory) as session:
            session.execute(text("UPDATE titles SET release_year=2000"))
            raise RuntimeError("abort")
    with Session(seeded) as session:
        assert session.scalar(select(func.min(Title.release_year))) == 2023


@pytest.mark.parametrize(
    "case",
    [
        "duplicate_genre",
        "bad_genre",
        "movie_season",
        "duplicate_season",
        "duplicate_episode",
        "wrong_movie",
        "empty_owner",
        "unowned_asset",
        "invalid_title",
        "duplicate_slug",
        "invalid_year",
        "invalid_duration",
        "double_owner",
    ],
)
def test_constraints(seeded: Engine, case: str) -> None:
    with Session(seeded) as session:
        film = fixture_uuid("fixture-1")
        series = fixture_uuid("fixture-9")
        season = fixture_uuid("fixture-9/season/1")
        operations = {
            "duplicate_genre": insert(title_genres).values(
                title_id=film, genre="drama"
            ),
            "bad_genre": insert(title_genres).values(title_id=film, genre="absent"),
            "movie_season": insert(Season).values(
                title_id=film, title_kind="movie", number=1, name="Invalid"
            ),
            "duplicate_season": insert(Season).values(
                title_id=series, title_kind="series", number=1, name="Duplicate"
            ),
            "duplicate_episode": insert(Episode).values(
                season_id=season, number=1, name="Duplicate"
            ),
            "wrong_movie": insert(Playable).values(movie_id=series, movie_kind="movie"),
            "empty_owner": insert(Playable).values(movie_id=film),
            "unowned_asset": insert(MediaAsset).values(
                playable_id=uuid4(), status="draft", version=1
            ),
            "invalid_title": update(Title)
            .where(Title.id == film)
            .values(kind="invalid"),
            "duplicate_slug": update(Title)
            .where(Title.id == film)
            .values(slug="crimson-metro"),
            "invalid_year": update(Title)
            .where(Title.id == film)
            .values(release_year=1600),
            "invalid_duration": update(Title)
            .where(Title.id == film)
            .values(duration_ms=0),
            "double_owner": insert(Playable).values(
                movie_id=film,
                movie_kind="movie",
                episode_id=fixture_uuid("fixture-9/season/1/episode/1"),
            ),
        }
        with pytest.raises(IntegrityError):
            session.execute(operations[case])
        session.rollback()


def test_valid_media_owners(seeded: Engine) -> None:
    with Session(seeded) as session:
        for fixture in ("fixture-1", "fixture-9"):
            session.execute(
                insert(MediaAsset).values(
                    playable_id=fixture_uuid(fixture + "/playable"),
                    version=1,
                    status="draft",
                )
            )
        assert session.scalar(select(func.count()).select_from(MediaAsset)) == 2
        session.rollback()


def test_readiness(seeded: Engine) -> None:
    api = create_app()

    @api.post("/test/request-transaction")
    def probe(session: Session = Depends(request_session)) -> dict[str, int]:
        session.execute(text("UPDATE titles SET release_year=2000"))
        return {"count": session.scalar(select(func.count()).select_from(Title)) or 0}

    with TestClient(api) as client:
        assert client.post("/test/request-transaction").json() == {"count": 14}
        assert client.get("/api/v1/ready").json() == {
            "status": "ready",
            "database": "ready",
        }
    with Session(seeded) as session:
        assert session.scalar(select(func.min(Title.release_year))) == 2023
    with pytest.MonkeyPatch.context() as variables:
        variables.setenv(
            "STREAMX_DATABASE_URL", "postgresql+psycopg://probe@127.0.0.1:1/unavailable"
        )
        with TestClient(create_app()) as client:
            assert client.get("/health").status_code == 200
            response = client.get("/api/v1/ready")
            assert response.status_code == 503
            assert response.json() == {"status": "not_ready", "database": "unavailable"}


def test_unconfigured() -> None:
    with pytest.MonkeyPatch.context() as variables:
        variables.delenv("STREAMX_DATABASE_URL", raising=False)
        with TestClient(create_app()) as client:
            assert client.get("/api/v1/ready").json()["database"] == "unconfigured"


def test_invalid_database_url() -> None:
    with pytest.raises(ValueError, match="Expected a PostgreSQL"):
        database_url("sqlite:///db")
