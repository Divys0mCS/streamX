"""Cookie authentication and profile endpoints."""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints
from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db.session import request_session
from .models import LoginSession, User
from .security import (
    PASSWORDS,
    AuthError,
    Cookies,
    Limiter,
    csrf_for,
    digest,
    perform_hash,
    verify,
)

ABSOLUTE = timedelta(days=7)
IDLE = timedelta(hours=24)
Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]
Db = Annotated[Session, Depends(request_session)]


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class Login(Payload):
    email: Annotated[EmailStr, Field(max_length=254)]
    password: str = Field(min_length=1, max_length=256, repr=False)


class ProfileChange(Payload):
    display_name: Name


class Register(Login, ProfileChange):
    password: str = Field(min_length=12, max_length=256, repr=False)


class Profile(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    email: str
    display_name: str
    role: Literal["user", "admin"]
    status: str
    created_at: datetime


def now() -> datetime:
    return datetime.now(UTC)


def unauthorized() -> AuthError:
    return AuthError(401, "AUTH_REQUIRED", "Sign in to continue.")


def invalid_credentials() -> AuthError:
    return AuthError(401, "INVALID_CREDENTIALS", "Email or password is incorrect.")


def active(session: LoginSession, user: User, stamp: datetime) -> bool:
    return (
        user.status == "active"
        and session.revoked_at is None
        and stamp < session.expires_at
        and stamp - session.last_active_at < IDLE
    )


def resolve(
    db: Session, raw: str | None, *, lock: bool = False
) -> tuple[LoginSession, User] | None:
    if raw is None:
        return None
    query = (
        select(LoginSession, User)
        .join(User, LoginSession.user_id == User.id)
        .where(LoginSession.token_digest == digest(raw))
    )
    if lock:
        # Serialize session mutations with login and privilege changes for this user.
        query = query.with_for_update(of=User)
    row = db.execute(query).one_or_none()
    if row is None:
        return None
    session, user = row
    return (session, user) if active(session, user, now()) else None


def clean_expired(db: Session, stamp: datetime) -> None:
    ids = (
        select(LoginSession.id)
        .where(
            or_(
                LoginSession.expires_at <= stamp,
                LoginSession.last_active_at <= stamp - IDLE,
            )
        )
        .order_by(LoginSession.last_active_at, LoginSession.id)
        .limit(100)
        .with_for_update(skip_locked=True)
    )
    db.execute(delete(LoginSession).where(LoginSession.id.in_(ids)))


def router_for(origins: list[str]) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["Authentication"])
    cookies = Cookies(origins)
    limiter = Limiter()

    def session_raw(request: Request) -> str | None:
        return cookies.cookie(request, cookies.session)

    def limit(request: Request, action: str, email: str = "") -> None:
        ip = request.client.host if request.client else "unknown"
        limiter.consume(f"{action}:client:{ip}", 30)
        if email:
            limiter.consume(
                f"{action}:account:{digest(email.encode('utf-8').hex()).hex()}", 8
            )

    def check_pre(request: Request, db: Session) -> None:
        raw = session_raw(request)
        expected = (
            csrf_for(raw)
            if raw and resolve(db, raw)
            else cookies.cookie(request, cookies.pre_auth)
        )
        cookies.validate(request, expected)

    def authenticated(
        request: Request, db: Session, *, mutate: bool = False
    ) -> tuple[LoginSession, User]:
        raw = session_raw(request)
        if mutate:
            cookies.validate(request, csrf_for(raw) if raw else None)
        found = resolve(db, raw, lock=True)
        if found is None:
            raise unauthorized()
        state, user = found
        # A new statement after acquiring the user lock sees concurrent revocation.
        db.refresh(state)
        stamp = now()
        if not active(state, user, stamp):
            raise unauthorized()
        if stamp - state.last_active_at >= timedelta(minutes=1):
            state.last_active_at = stamp
        return state, user

    def require_admin(request: Request, db: Db) -> Profile:
        _, user = authenticated(request, db)
        if user.role != "admin":
            raise AuthError(403, "FORBIDDEN", "Administrator access required.")
        profile = Profile.model_validate(user)
        db.commit()
        return profile

    @router.get("/auth/csrf")
    def csrf(request: Request, response: Response, db: Db) -> dict[str, str]:
        limit(request, "csrf")
        raw = session_raw(request)
        if raw and resolve(db, raw):
            return {"token": csrf_for(raw)}
        token = cookies.cookie(request, cookies.pre_auth) or secrets.token_urlsafe(32)
        cookies.set(response, cookies.pre_auth, token, 600)
        return {"token": token}

    @router.post("/auth/register", status_code=202)
    def register(body: Register, request: Request, db: Db) -> dict[str, str]:
        email = body.email.lower()
        limit(request, "register", email)
        check_pre(request, db)
        encoded = perform_hash(lambda: PASSWORDS.hash(body.password))
        db.add(
            User(
                email=email,
                display_name=body.display_name,
                password_hash=encoded,
                role="user",
            )
        )
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            if (
                getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
                != "uq_users_email"
            ):
                raise
        return {"status": "accepted"}

    @router.post("/auth/login")
    def login(body: Login, request: Request, response: Response, db: Db) -> Profile:
        email = body.email.lower()
        limit(request, "login", email)
        check_pre(request, db)
        user = db.scalar(select(User).where(User.email == email))
        encoded = user.password_hash if user else None
        if not verify(encoded, body.password) or user is None:
            raise invalid_credentials()
        db.refresh(user, with_for_update=True)
        if user.status != "active" or user.password_hash != encoded:
            raise invalid_credentials()
        stamp = now()
        raw = secrets.token_urlsafe(32)
        previous = session_raw(request)
        if previous:
            db.execute(
                update(LoginSession)
                .where(
                    LoginSession.user_id == user.id,
                    LoginSession.token_digest == digest(previous),
                    LoginSession.revoked_at.is_(None),
                )
                .values(revoked_at=stamp)
            )
        user.last_login_at = stamp
        if PASSWORDS.check_needs_rehash(user.password_hash):
            user.password_hash = perform_hash(lambda: PASSWORDS.hash(body.password))
        db.add(
            LoginSession(
                user_id=user.id,
                token_digest=digest(raw),
                created_at=stamp,
                last_active_at=stamp,
                expires_at=stamp + ABSOLUTE,
            )
        )
        clean_expired(db, stamp)
        profile = Profile.model_validate(user)
        db.commit()
        cookies.clear(response, cookies.pre_auth)
        cookies.set(response, cookies.session, raw, int(ABSOLUTE.total_seconds()))
        return profile

    @router.get("/auth/me")
    def me(request: Request, db: Db) -> Profile:
        _, user = authenticated(request, db)
        profile = Profile.model_validate(user)
        db.commit()
        return profile

    @router.patch("/users/me")
    def change(body: ProfileChange, request: Request, db: Db) -> Profile:
        limit(request, "profile")
        _, user = authenticated(request, db, mutate=True)
        user.display_name = body.display_name
        profile = Profile.model_validate(user)
        db.commit()
        return profile

    @router.post("/auth/logout", status_code=204)
    @router.post("/auth/logout-all", status_code=204)
    def logout(request: Request, response: Response, db: Db) -> None:
        limit(request, "logout")
        session, user = authenticated(request, db, mutate=True)
        stamp = now()
        if request.url.path.endswith("/logout-all"):
            db.execute(
                update(LoginSession)
                .where(
                    LoginSession.user_id == user.id, LoginSession.revoked_at.is_(None)
                )
                .values(revoked_at=stamp)
            )
        else:
            session.revoked_at = stamp
        db.commit()
        cookies.clear(response, cookies.session)
        cookies.clear(response, cookies.pre_auth)

    @router.get("/auth/admin-check")
    def admin_check(_: Annotated[Profile, Depends(require_admin)]) -> dict[str, str]:
        return {"status": "authorized"}

    return router
