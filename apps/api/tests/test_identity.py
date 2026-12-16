"""Account checks backed by the same isolated PostgreSQL migration fixture."""
# ruff: noqa: F811

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session

from test_database import engine, seeded  # noqa: F401
from app.auth.admin import set_role
from app.auth.models import LoginSession, User
from app.auth.routes import now
from app.auth.security import AuthError, Limiter
from app.main import create_app

URL = "/api/v1/auth/"
ORIGIN = "https://localhost:3000"
PASSWORD = " synthetic passphrase with spaces ! "


@pytest.fixture
def connect(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STREAMX_ORIGINS", ORIGIN)
    monkeypatch.setenv("STREAMX_COOKIE_SECURE", "1")


def client() -> TestClient:
    return TestClient(create_app(), base_url="https://localhost")


def address() -> str:
    return uuid4().hex + "@example.com"


def headers(c: TestClient) -> dict[str, str]:
    result = c.get(URL + "csrf")
    assert result.status_code == 200 and result.headers["cache-control"] == "no-store"
    return {"Origin": ORIGIN, "X-CSRF-Token": str(result.json()["token"])}


def register(c: TestClient, email: str) -> int:
    result = c.post(
        URL + "register",
        json={"email": email, "display_name": "Demo Viewer", "password": PASSWORD},
        headers=headers(c),
    )
    assert result.json() == {"status": "accepted"}
    return int(result.status_code)


def login(c: TestClient, email: str, password: str = PASSWORD) -> int:
    response = c.post(
        URL + "login", json={"email": email, "password": password}, headers=headers(c)
    )
    return int(response.status_code)


def test_register_and_verify(seeded: Engine, connect: None) -> None:
    email = address()
    with client() as c:
        assert register(c, email.upper()) == 202 and register(c, email) == 202
        assert login(c, email, PASSWORD.strip()) == 401
        result = c.post(
            URL + "login",
            json={"email": email, "password": PASSWORD},
            headers=headers(c),
        )
        assert result.status_code == 200
        cookie = next(
            x
            for x in result.headers.get_list("set-cookie")
            if x.startswith("__Host-streamx_session=")
        )
        assert all(
            attr in cookie
            for attr in (
                "Secure",
                "HttpOnly",
                "SameSite=lax",
                "Path=/",
                "Max-Age=604800",
            )
        )
        assert "Domain=" not in cookie
        profile = c.get(URL + "me").json()
        assert profile["email"] == email and profile["role"] == "user"
        assert "password_hash" not in profile and "token" not in profile
    with Session(seeded) as db:
        user = db.scalars(select(User).where(User.email == email)).one()
        assert (
            user.password_hash.startswith("$argon2id$")
            and PASSWORD not in user.password_hash
        )
        assert user.last_login_at is not None
        assert (
            len(
                db.scalars(select(LoginSession).where(LoginSession.user_id == user.id))
                .one()
                .token_digest
            )
            == 32
        )


def test_concurrent_registration(seeded: Engine, connect: None) -> None:
    email = address()

    def create(_: int) -> int:
        with client() as c:
            return register(c, email)

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(create, range(2))) == [202, 202]
    with Session(seeded) as db:
        assert (
            db.scalar(select(func.count()).select_from(User).where(User.email == email))
            == 1
        )


def test_sessions_profile_and_revocation(seeded: Engine, connect: None) -> None:
    email = address()
    with client() as a, client() as b:
        assert a.get(URL + "me").status_code == 401
        assert (
            register(a, email) == 202
            and login(a, email) == 200
            and login(b, email) == 200
        )
        old = a.cookies.get("__Host-streamx_session")
        assert login(a, email) == 200 and a.cookies.get("__Host-streamx_session") != old
        with client() as replay:
            assert (
                replay.get(
                    URL + "me", headers={"Cookie": f"__Host-streamx_session={old}"}
                ).status_code
                == 401
            )
        assert (
            a.patch(
                "/api/v1/users/me",
                json={"display_name": "Changed Viewer"},
                headers=headers(a),
            ).status_code
            == 200
        )
        assert b.get(URL + "me").json()["display_name"] == "Changed Viewer"
        assert a.post(URL + "logout", json={}, headers=headers(a)).status_code == 204
        assert (
            a.get(URL + "me").status_code == 401
            and b.get(URL + "me").status_code == 200
        )
        assert login(a, email) == 200
        assert (
            b.post(URL + "logout-all", json={}, headers=headers(b)).status_code == 204
        )
        assert (
            a.get(URL + "me").status_code == 401
            and b.get(URL + "me").status_code == 401
        )


@pytest.mark.parametrize("idle", [True, False])
def test_expiration(seeded: Engine, connect: None, idle: bool) -> None:
    email = address()
    with client() as c:
        assert register(c, email) == 202 and login(c, email) == 200
        stamp = now()
        with Session(seeded) as db:
            uid = db.scalar(select(User.id).where(User.email == email))
            db.execute(
                update(LoginSession)
                .where(LoginSession.user_id == uid)
                .values(
                    created_at=stamp - timedelta(days=2),
                    last_active_at=stamp - timedelta(hours=25 if idle else 1),
                    expires_at=stamp + timedelta(hours=1 if idle else -1),
                )
            )
            db.commit()
        assert c.get(URL + "me").status_code == 401


def test_csrf_roles_and_safe_errors(seeded: Engine, connect: None) -> None:
    email = address()
    body = {"email": email, "password": PASSWORD, "display_name": "Fictional Viewer"}
    with client() as c:
        csrf = headers(c)
        assert (
            c.post(URL + "register", json=body, headers={"Origin": ORIGIN}).status_code
            == 403
        )
        assert (
            c.post(
                URL + "register",
                json=body,
                headers={**csrf, "Origin": "https://example.com"},
            ).status_code
            == 403
        )
        bad = c.post(URL + "register", json={**body, "role": "admin"}, headers=csrf)
        assert bad.status_code == 422 and PASSWORD not in bad.text
        assert bad.json()["error"]["request_id"] == bad.headers["x-request-id"]
        assert (
            c.post(
                URL + "register", json={**body, "password": "x" * 5000}, headers=csrf
            ).status_code
            == 413
        )
        assert register(c, email) == 202 and login(c, email) == 200
        assert (
            c.patch(
                "/api/v1/users/me", json={"display_name": "Rejected"}, headers=csrf
            ).status_code
            == 403
        )
        assert c.get(URL + "admin-check").status_code == 403
        set_role(email, "admin")
        assert c.get(URL + "me").status_code == 401
        assert login(c, email) == 200 and c.get(URL + "admin-check").status_code == 200
        with Session(seeded) as db:
            db.execute(
                update(User).where(User.email == email).values(status="disabled")
            )
            db.commit()
        assert c.get(URL + "me").status_code == 401 and login(c, email) == 401


def test_rate_limit(seeded: Engine, connect: None) -> None:
    with client() as c:
        email = address()
        for _ in range(8):
            assert login(c, email) == 401
        result = c.post(
            URL + "login",
            json={"email": email, "password": PASSWORD},
            headers=headers(c),
        )
        assert result.status_code == 429 and result.headers["retry-after"] == "60"
    time = [0.0]
    limiter = Limiter(lambda: time[0])
    limiter.consume("test", 1)
    with pytest.raises(AuthError):
        limiter.consume("test", 1)
    time[0] = 60.0
    limiter.consume("test", 1)
