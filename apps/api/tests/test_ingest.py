"""Targeted ingestion regressions with real PostgreSQL and synthetic specimens."""

# ruff: noqa: F401, F811
import hashlib
import json
from pathlib import Path
from email.message import Message
from urllib.error import HTTPError

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session, sessionmaker
from uuid import UUID

from app.jobs.service import process

from app.auth.models import User
from app.auth.security import AuthError
from app.db.models import Episode, Season, Title
from app.ingest import tmdb
from app.ingest.models import AdminChange
from app.media.register import playable_for
from test_database import engine, seeded
from test_identity import address, client, connect, headers, login, register
from test_playback import files

ADMIN = "/api/v1/admin"


def admin_login(c: TestClient, db_engine: Engine) -> None:
    email = address()
    assert register(c, email) == 202
    with Session(db_engine) as db:
        db.execute(update(User).where(User.email == email).values(role="admin"))
        db.commit()
    assert login(c, email) == 200


def demo_tmdb(path: str, **params: str | int) -> tmdb.JSON:
    if path.startswith(("/search/", "/trending/")) or path.endswith("/popular"):
        return {
            "total_pages": 3,
            "results": [
                {"id": 101 if "/movie" in path else 201, "name": "Mock metadata title"}
            ],
        }
    if "/season/" in path:
        return {
            "id": 301,
            "season_number": 1,
            "name": "Season 1",
            "episodes": [
                {
                    "id": 401,
                    "episode_number": 1,
                    "name": "Pilot",
                    "overview": "Mock episode",
                    "runtime": 25,
                }
            ],
        }
    kind, identifier = path.strip("/").split("/")
    return {
        "id": int(identifier),
        "name": "Mock metadata title",
        "overview": "Provider fixture description",
        "release_date": "2025-01-02",
        "first_air_date": "2025-01-02",
        "original_language": "en",
        "runtime": 80,
        "vote_average": 7.4,
        "popularity": 13.1,
        "genres": [{"name": "Drama"}],
        "production_countries": [{"name": "India"}],
        "seasons": [{"season_number": 1}] if kind == "tv" else [],
        "credits": {
            "cast": [{"name": "Demo Actor", "character": "Lead"}],
            "crew": [{"name": "Demo Director", "job": "Director"}],
        },
        "watch/providers": {
            "results": {"IN": {"flatrate": [{"provider_name": "Demo provider"}]}}
        },
    }


def test_import_refresh_industry_publication_and_relationships(
    seeded: Engine,
    connect: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tmdb, "request", demo_tmdb)
    with client() as c, client() as member:
        assert c.get(ADMIN + "/inventory").status_code == 401
        email = address()
        assert register(member, email) == 202 and login(member, email) == 200
        assert member.get(ADMIN + "/tmdb?query=test").status_code == 403
        admin_login(c, seeded)
        for feed in ("search", "popular", "trending"):
            assert (
                c.get(ADMIN + f"/tmdb?query=demo&page=2&feed={feed}").json()["pages"]
                == 3
            )
        url = ADMIN + "/tmdb"
        body = {
            "kind": "movie",
            "provider_id": 101,
            "industry": "bollywood",
            "region": "IN",
        }
        assert c.post(url, json=body).status_code == 403
        auth = headers(c)
        ingest = c.post(url, json=body, headers=auth)
        assert ingest.status_code == 200, ingest.text
        title = ingest.json()["id"]
        assert c.post(url, json=body, headers=auth).json()["id"] == title
        public = "/api/v1/catalogue/titles/tmdb-movie-101"
        assert member.get(public).status_code == 404
        assert member.get(public + "/provider").json() is None
        assert (
            c.patch(
                ADMIN + f"/titles/{title}",
                headers=auth,
                json={
                    "name": "Published metadata title",
                    "synopsis": "Public listing",
                    "industry": "bollywood",
                    "published": True,
                },
            ).status_code
            == 200
        )
        published = member.get(public).json()
        assert (
            published["industry"] == "bollywood" and published["language"] == "english"
        )
        assert published["playback_available"] is False
        assert member.get(public + "/provider").json()["metadata"]["availability"][
            "IN"
        ]["flatrate"] == ["Demo provider"]
        assert c.post(url, json=body, headers=auth).status_code == 200
        assert member.get(public).status_code == 200
        tv = {"kind": "tv", "provider_id": 201, "industry": "hollywood", "region": "US"}
        assert c.post(url, json=tv, headers=auth).status_code == 200
        assert c.post(url, json=tv, headers=auth).status_code == 200
        with Session(seeded) as db:
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(Title)
                    .where(Title.slug == "tmdb-movie-101")
                )
                == 1
            )
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(Episode)
                    .join(Season)
                    .join(Title, Title.id == Season.title_id)
                    .where(Episode.name == "Pilot", Title.slug == "tmdb-tv-201")
                )
                == 1
            )
            assert (db.scalar(select(func.count()).select_from(AdminChange)) or 0) >= 6


def test_upload_validation_duplicate_and_revocation(
    seeded: Engine,
    connect: None,
    files: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    media_root = tmp_path / "media"
    monkeypatch.setenv("STREAMX_MEDIA_ROOT", str(media_root))
    monkeypatch.setenv("STREAMX_JOB_ROOT", str(tmp_path / "staging"))
    with Session(seeded) as db:
        playable = playable_for(db, "the-last-monsoon")
    path = ADMIN + f"/uploads/{playable}"
    attestation = json.dumps(
        {
            "rights_holder": "Demo",
            "license": "Synthetic",
            "origin": "Test pattern",
            "confirmed": True,
        }
    )
    with client() as c:
        admin_login(c, seeded)
        auth = {
            **headers(c),
            "content-type": "video/mp4",
            "x-streamx-provenance": attestation,
        }
        assert c.put(path, content=b"x").status_code == 403
        bad = c.put(path, content=b"not video", headers=auth)
        assert bad.status_code == 202
        process(sessionmaker(seeded), UUID(bad.json()["id"]))
        assert c.get(ADMIN + "/jobs/" + bad.json()["id"]).json()["status"] == "dead"
        assert not list(media_root.glob("*.mp4"))
        sample = (files / "monsoon-demo.mp4").read_bytes()
        assert (
            c.put(
                path, content=sample, headers={**auth, "x-content-sha256": "wrong"}
            ).status_code
            == 422
        )
        good = c.put(path, content=sample, headers=auth)
        assert good.status_code == 202, good.text
        assert good.json()["sha256"] == hashlib.sha256(sample).hexdigest()
        process(sessionmaker(seeded), UUID(good.json()["id"]))
        completed = c.get(ADMIN + "/jobs/" + good.json()["id"]).json()
        assert completed["status"] == "succeeded"
        duplicate = c.put(path, content=sample, headers=auth)
        assert duplicate.status_code == 202
        process(sessionmaker(seeded), UUID(duplicate.json()["id"]))
        assert (
            c.get(ADMIN + "/jobs/" + duplicate.json()["id"]).json()["source_id"]
            == completed["source_id"]
        )
        assert len(list(media_root.glob("*.mp4"))) == 1
        session = c.post(
            "/api/v1/playback/sessions",
            json={"playable_id": str(playable)},
            headers=auth | {"content-type": "application/json"},
        )
        assert session.status_code == 201
        media = "/api/v1/playback/sessions/" + session.json()["id"] + "/media"
        assert c.get(media, headers={"Range": "bytes=0-15"}).content == sample[:16]
        assert (
            c.delete(
                ADMIN + "/sources/" + completed["source_id"], headers=auth
            ).status_code
            == 200
        )
        assert c.get(media).status_code == 404


def test_tmdb_rate_limit_is_redacted_and_authenticated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STREAMX_TMDB_TOKEN", "private-test-token")
    monkeypatch.delenv("STREAMX_TMDB_ATTRIBUTION_READY", raising=False)
    with pytest.raises(AuthError, match="TMDB_ATTRIBUTION_REQUIRED"):
        tmdb.request("/movie/101")
    monkeypatch.setenv("STREAMX_TMDB_ATTRIBUTION_READY", "1")

    class Limiter:
        def open(self, request: object, timeout: int) -> None:
            raise HTTPError(
                "https://api.themoviedb.org", 429, "credential details", Message(), None
            )

    monkeypatch.setattr(tmdb, "build_opener", lambda _: Limiter())
    with pytest.raises(AuthError) as error:
        tmdb.request("/movie/101")
    assert error.value.status == 429
    assert "private-test-token" not in str(error.value)


def test_private_s3_round_trip(
    seeded: Engine,
    connect: None,
    files: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    import os
    from urllib.parse import urlsplit
    from uuid import uuid4
    from app.media.s3 import S3Storage

    monkeypatch.setenv("STREAMX_JOB_ROOT", str(tmp_path / "staging"))
    endpoint = os.getenv("STREAMX_TEST_S3_ENDPOINT")
    if not endpoint:
        pytest.skip("Set STREAMX_TEST_S3_ENDPOINT to an isolated local S3 emulator")
    assert urlsplit(endpoint).hostname in {"localhost", "127.0.0.1", "::1"}
    monkeypatch.setenv("STREAMX_S3_ENDPOINT", endpoint)
    monkeypatch.setenv("STREAMX_S3_BUCKET", "streamx-test-" + uuid4().hex)
    monkeypatch.setenv("STREAMX_S3_ACCESS_KEY", "test")
    monkeypatch.setenv("STREAMX_S3_SECRET_KEY", "test")
    client_s3 = S3Storage()
    client_s3.call("create_bucket", Bucket=client_s3.bucket)
    try:
        with Session(seeded) as db:
            playable = playable_for(db, "ember-line")
        with client() as c:
            admin_login(c, seeded)
            auth = headers(c)
            sample = (files / "signal-demo.mp4").read_bytes()
            result = c.put(
                ADMIN + f"/uploads/{playable}?backend=s3",
                content=sample,
                headers={
                    **auth,
                    "content-type": "video/mp4",
                    "x-streamx-provenance": json.dumps(
                        {
                            "rights_holder": "Demo",
                            "license": "Synthetic",
                            "origin": "Test pattern",
                            "confirmed": True,
                        }
                    ),
                },
            )
            assert result.status_code == 202, result.text
            process(sessionmaker(seeded), UUID(result.json()["id"]))
            assert (
                c.get(ADMIN + "/jobs/" + result.json()["id"]).json()["status"]
                == "succeeded"
            )
            objects = client_s3.call("list_objects_v2", Bucket=client_s3.bucket)[
                "Contents"
            ]
            assert len(objects) == 1 and objects[0]["Size"] == len(sample)
            session = c.post(
                "/api/v1/playback/sessions",
                json={"playable_id": str(playable)},
                headers=auth,
            )
            assert session.status_code == 201, session.text
            assert session.json()["reference"].startswith("/playback-api/")
            media = "/api/v1/playback/sessions/" + session.json()["id"] + "/media"
            ranged = c.get(media, headers={"Range": "bytes=4-31"})
            assert ranged.status_code == 206 and ranged.content == sample[4:32]
            assert c.head(media).headers["Content-Length"] == str(len(sample))
            with client() as guest:
                assert guest.get(media).status_code == 401
    finally:
        for obj in client_s3.call("list_objects_v2", Bucket=client_s3.bucket).get(
            "Contents", []
        ):
            client_s3.call("delete_object", Bucket=client_s3.bucket, Key=obj["Key"])
        client_s3.call("delete_bucket", Bucket=client_s3.bucket)
