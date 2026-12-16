"""Read-only catalogue integration checks against migrated PostgreSQL."""

# ruff: noqa: F811
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, event, insert, select, update
from sqlalchemy.orm import Session
from test_database import engine, seeded  # noqa: F401

from app.db.models import Episode, Season, Title
from app.db.seed import seed
from app.main import create_app

BASE = "/api/v1/catalogue"


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        (
            "industry=bollywood&type=movie",
            {"crimson-metro", "midnight-raga", "paper-kingdom", "the-last-monsoon"},
        ),
        (
            "industry=hollywood&type=movie",
            {"ember-line", "glass-county", "orbit-of-dust", "signal-beyond"},
        ),
        ("industry=hollywood&language=hindi", set()),
        ("industry=hollywood&audio=hindi", {"signal-beyond"}),
        ("type=series", {"lantern-coast", "north-of-tomorrow", "the-ledger-room"}),
        ("type=tv", {"aurora-market", "field-notes", "sunday-table"}),
        ("industry=bollywood&type=movie&genres=action", {"crimson-metro"}),
        (
            "industry=bollywood&type=movie&genres=action,mystery",
            {"crimson-metro", "midnight-raga", "the-last-monsoon"},
        ),
        (
            "industry=hollywood&genres=mystery,science-fiction&year=2025&language=english&country=us",
            {"signal-beyond"},
        ),
        ("industry=hollywood&type=movie&from=2025&to=2025", {"signal-beyond"}),
        ("q=SiGnAl+beyond", {"signal-beyond"}),
        ("q=observatory", {"glass-county"}),
        ("q=Science+Fiction&industry=hollywood", {"signal-beyond", "orbit-of-dust"}),
        (
            "q=bollywood+hindi&type=movie",
            {"crimson-metro", "midnight-raga", "paper-kingdom", "the-last-monsoon"},
        ),
        ("q=%25_", set()),
    ],
)
def test_filters(seeded: Engine, query: str, expected: set[str]) -> None:
    with TestClient(create_app()) as client:
        path = "search" if query.startswith("q=") else "titles"
        response = client.get(f"{BASE}/{path}?{query}")
        assert response.status_code == 200, response.text
        data = response.json()
        slugs = [item["slug"] for item in data["items"]]
        assert set(slugs) == expected and len(slugs) == data["total"] == len(expected)


@pytest.mark.parametrize(
    "query",
    [
        "sort=secret",
        "page=0",
        "page_size=51",
        "from=2026&to=2025",
        "year=2024&from=2025",
        "genres=unknown",
        "genres=action,,crime",
        "country=unknown",
        "industry=unknown",
        "language=unknown",
        "type=game",
        "extra=1",
        "q=%00",
        "q=" + "a" * 121,
    ],
)
def test_validation(seeded: Engine, query: str) -> None:
    with TestClient(create_app()) as client:
        result = client.get(f"{BASE}/titles?{query}")
        assert result.status_code == 422 and "error" in result.json()


def test_pagination_titles_and_metadata(seeded: Engine) -> None:
    with Session(seeded) as session:
        session.execute(
            update(Title)
            .where(Title.slug == "signal-beyond")
            .values(poster="/private/internal-storage.jpg")
        )
        session.commit()
    try:
        with TestClient(create_app()) as client:
            assert (
                client.get(f"{BASE}/titles/signal-beyond").json()["poster"]
                == "/art/catalogue-placeholder.svg"
            )
    finally:
        with Session(seeded) as session:
            seed(session)
            session.commit()
    with TestClient(create_app()) as client:
        gathered: list[str] = []
        for page in range(1, 8):
            result = client.get(f"{BASE}/titles?sort=az&page_size=2&page={page}").json()
            assert (
                result["page"] == page
                and result["pages"] == 7
                and result["total"] == 14
            )
            assert result["has_next"] == (page < 7) and result["has_previous"] == (
                page > 1
            )
            gathered.extend(title["title"] for title in result["items"])
        assert gathered == sorted(set(gathered), key=str.lower)
        reverse = client.get(f"{BASE}/titles?sort=za").json()
        assert [t["title"] for t in reverse["items"]] == list(reversed(gathered))
        first = client.get(f"{BASE}/titles?sort=latest&page_size=2").json()
        assert first["items"][0]["year"] == 2026
        assert first == client.get(f"{BASE}/titles?sort=latest&page_size=2").json()
        for sort in ("popular", "added", "oldest", "rated"):
            assert client.get(f"{BASE}/titles?sort={sort}").status_code == 200
        ref = client.get(f"{BASE}/references").json()
        assert len(ref["genres"]) == 20
        assert ref["genres"] == client.get(f"{BASE}/genres").json()
        assert len(client.get(f"{BASE}/industries").json()) == 4
        assert len(client.get(f"{BASE}/languages").json()) == 4
        assert len(client.get(f"{BASE}/countries").json()) == 3
        t = client.get(f"{BASE}/titles/signal-beyond").json()
        assert t["audio"] == ["english", "hindi"] and t["language"] == "english"
        assert t["industry"] == "hollywood" and t["playback_available"] is False
        assert "storage_key" not in t


def test_visibility_and_seed_preserves_unpublished(seeded: Engine) -> None:
    with Session(seeded) as session:
        session.execute(
            update(Title).where(Title.slug == "the-ledger-room").values(published=False)
        )
        seed(session)
        season = session.scalar(
            select(Season.id)
            .join(Title, Title.id == Season.title_id)
            .where(Title.slug == "the-ledger-room")
        )
        session.commit()
    try:
        with TestClient(create_app()) as client:
            for path in (
                "titles/the-ledger-room",
                "titles/the-ledger-room/seasons",
                f"seasons/{season}/episodes",
                "titles/absent",
            ):
                assert client.get(f"{BASE}/{path}").status_code == 404
            assert client.get(f"{BASE}/search?q=Ledger").json()["total"] == 0
            assert all(
                row["slug"] != "the-ledger-room"
                for row in client.get(f"{BASE}/titles?genres=crime").json()["items"]
            )
    finally:
        with Session(seeded) as session:
            session.execute(
                update(Title)
                .where(Title.slug == "the-ledger-room")
                .values(published=True)
            )
            session.commit()


def test_season_and_episode_order(seeded: Engine) -> None:
    with Session(seeded) as session:
        origin = session.execute(
            select(Season.id, Title.id)
            .join(Title, Title.id == Season.title_id)
            .where(Title.slug == "the-ledger-room")
        ).one()
        first, title_id = origin
        extra, second, third = uuid4(), uuid4(), uuid4()
        session.execute(
            insert(Season).values(
                id=extra,
                title_id=title_id,
                title_kind="series",
                number=2,
                name="Another season",
            )
        )
        session.execute(
            insert(Episode).values(
                [
                    {
                        "id": third,
                        "season_id": first,
                        "number": 3,
                        "name": "Later",
                        "synopsis": None,
                        "duration_ms": None,
                    },
                    {
                        "id": second,
                        "season_id": first,
                        "number": 2,
                        "name": "Follow-up",
                        "synopsis": "Continues the story",
                        "duration_ms": 1600,
                    },
                ]
            )
        )
        session.commit()
    try:
        with TestClient(create_app()) as client:
            assert [
                row["number"]
                for row in client.get(f"{BASE}/titles/the-ledger-room/seasons").json()
            ] == [1, 2]
            assert client.get(f"{BASE}/titles/signal-beyond/seasons").status_code == 404
            rows = client.get(
                f"{BASE}/seasons/{first}/episodes?title_slug=the-ledger-room"
            ).json()
            assert [row["number"] for row in rows] == [1, 2, 3]
            assert (
                rows[1]["synopsis"] == "Continues the story"
                and rows[1]["duration_ms"] == 1600
            )
            assert all(row["playback_available"] is False for row in rows)
            assert (
                client.get(
                    f"{BASE}/seasons/{first}/episodes?title_slug=lantern-coast"
                ).status_code
                == 404
            )
    finally:
        from sqlalchemy import delete

        with Session(seeded) as session:
            session.execute(delete(Episode).where(Episode.id.in_([second, third])))
            session.execute(delete(Season).where(Season.id == extra))
            session.commit()


def test_outage(seeded: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "STREAMX_DATABASE_URL", "postgresql+psycopg://probe@127.0.0.1:1/unreachable"
    )
    with TestClient(create_app()) as client:
        response = client.get(f"{BASE}/titles")
        assert response.status_code == 503 and "unreachable" not in response.text
        assert client.get("/health").status_code == 200


def test_query_count_and_pool_cleanup(seeded: Engine) -> None:
    app = create_app()
    with TestClient(app) as client:
        engine = app.state.database_engine
        calls: list[str] = []

        def executed(
            _conn: object,
            _cursor: object,
            statement: str,
            _parameters: object,
            _context: object,
            _many: bool,
        ) -> None:
            calls.append(statement)

        event.listen(engine, "before_cursor_execute", executed)
        try:
            assert (
                client.get(
                    f"{BASE}/titles?industry=hollywood&genres=mystery"
                ).status_code
                == 200
            )
            assert len(calls) == 3
            assert engine.pool.checkedout() == 0
        finally:
            event.remove(engine, "before_cursor_execute", executed)
