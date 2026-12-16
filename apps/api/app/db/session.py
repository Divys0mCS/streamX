"""Explicit synchronous unit of work with bounded connection acquisition."""

import os
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session, sessionmaker


class DatabaseSettings(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)
    pool_size: int = Field(4, ge=1, le=20)
    timeout: int = Field(3, ge=1, le=10)

    @classmethod
    def from_env(cls) -> "DatabaseSettings":
        return cls.model_validate(
            {
                "pool_size": os.getenv("STREAMX_DB_POOL_SIZE", "4"),
                "timeout": os.getenv("STREAMX_DB_TIMEOUT", "3"),
            }
        )


def database_url(raw: str) -> URL:
    try:
        url = make_url(raw)
        if (
            url.drivername != "postgresql+psycopg"
            or not (url.host and url.database and url.username)
            or url.query
        ):
            raise ValueError
        return url
    except (ArgumentError, ValueError, TypeError):
        raise ValueError(
            "Expected a PostgreSQL Psycopg URL with host, database and user"
        ) from None


def engine_for(raw: str, settings: DatabaseSettings | None = None) -> Engine:
    config = settings or DatabaseSettings.from_env()
    return create_engine(
        database_url(raw),
        pool_size=config.pool_size,
        max_overflow=0,
        pool_timeout=config.timeout,
        pool_pre_ping=True,
        hide_parameters=True,
        connect_args={
            "connect_timeout": config.timeout,
            "options": f"-c statement_timeout={config.timeout * 1000}",
        },
    )


@contextmanager
def transaction(factory: sessionmaker[Session]) -> Iterator[Session]:
    with factory.begin() as session:
        yield session


def request_session(request: Request) -> Iterator[Session]:
    factory: sessionmaker[Session] | None = request.app.state.database_sessions
    if factory is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=503, detail="Database unavailable")
    with factory() as session:
        # A write handler defines its own explicit transaction before responding.
        yield session
