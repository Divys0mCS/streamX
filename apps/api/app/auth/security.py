"""Local auth security policy and bounded Argon2 work."""

import hashlib
import hmac
import os
import re
import secrets
from collections.abc import Callable
from threading import BoundedSemaphore, Lock
from time import monotonic

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Request, Response

TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
PASSWORDS = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2)
HASH_SLOTS = BoundedSemaphore(4)
DUMMY = PASSWORDS.hash(secrets.token_urlsafe(32))


class AuthError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message


def busy() -> AuthError:
    return AuthError(429, "RATE_LIMITED", "Too many attempts. Try again shortly.")


def perform_hash[T](action: Callable[[], T]) -> T:
    if not HASH_SLOTS.acquire(blocking=False):
        raise busy()
    try:
        return action()
    finally:
        HASH_SLOTS.release()


def verify(encoded: str | None, password: str) -> bool:
    try:
        return (
            perform_hash(lambda: PASSWORDS.verify(encoded or DUMMY, password))
            and encoded is not None
        )
    except VerificationError:
        return False


class Limiter:
    """Fixed-window counters. Saturation fails closed until a window expires."""

    def __init__(self, clock: Callable[[], float] = monotonic) -> None:
        self.clock = clock
        self.lock = Lock()
        self.entries: dict[str, tuple[float, int]] = {}

    def consume(self, key: str, limit: int) -> None:
        now = self.clock()
        with self.lock:
            end, count = self.entries.get(key, (0, 0))
            if end <= now:
                if len(self.entries) >= 4096:
                    self.entries = {k: v for k, v in self.entries.items() if v[0] > now}
                    if len(self.entries) >= 4096:
                        raise busy()
                end, count = now + 60, 0
            if count >= limit:
                raise busy()
            self.entries[key] = end, count + 1


def digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("ascii")).digest()


def csrf_for(raw_session: str) -> str:
    return hmac.new(
        raw_session.encode("ascii"), b"streamx/csrf/v1", hashlib.sha256
    ).hexdigest()


class Cookies:
    def __init__(self, origins: list[str]) -> None:
        setting = os.getenv("STREAMX_COOKIE_SECURE", "1")
        if setting not in ("0", "1"):
            raise ValueError("STREAMX_COOKIE_SECURE must be 0 or 1")
        self.origins = frozenset(origins)
        self.secure = setting == "1"
        if not self.secure:
            from urllib.parse import urlsplit

            if any(
                urlsplit(origin).hostname not in ("localhost", "127.0.0.1")
                for origin in origins
            ):
                raise ValueError("Insecure cookies are restricted to local origins")
        prefix = "__Host-" if self.secure else ""
        self.session = prefix + "streamx_session"
        self.pre_auth = prefix + "streamx_csrf"

    def cookie(self, request: Request, name: str) -> str | None:
        raw = request.cookies.get(name, "")
        return raw if TOKEN.fullmatch(raw) else None

    def set(self, response: Response, name: str, value: str, seconds: int) -> None:
        response.set_cookie(
            name,
            value,
            max_age=seconds,
            expires=seconds,
            httponly=True,
            secure=self.secure,
            samesite="lax",
            path="/",
        )

    def clear(self, response: Response, name: str) -> None:
        response.delete_cookie(
            name, httponly=True, secure=self.secure, samesite="lax", path="/"
        )

    def validate(self, request: Request, expected: str | None) -> None:
        origins = request.headers.getlist("origin")
        received = request.headers.getlist("x-csrf-token")
        if (
            len(origins) != 1
            or origins[0] not in self.origins
            or len(received) != 1
            or not received[0].isascii()
            or len(received[0]) > 64
            or expected is None
            or not secrets.compare_digest(received[0], expected)
        ):
            raise AuthError(403, "CSRF_REJECTED", "Refresh the page and try again.")
