"""Local application foundation and operational health."""

import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, Response
from redis import Redis
from redis.asyncio import Redis as AsyncRedis
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker
from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware

from .auth.routes import router_for
from .auth.security import AuthError
from .catalogue.routes import router as catalogue_router
from .db.session import engine_for
from .ingest.routes import router_for as ingest_router_for
from .library import router_for as library_router_for
from .live.routes import router_for as live_router_for
from .media.routes import router_for as playback_router_for

from .rooms.maintenance import maintain_rooms
from .rooms.routes import router_for as rooms_router_for

logger = logging.getLogger("uvicorn.error")


class Settings(BaseModel):
    environment: str = Field(default="development", pattern="^(development|test)$")
    port: int = Field(default=8100, ge=1024, le=65535)
    origins: list[str] = ["http://127.0.0.1:3000", "http://localhost:3000"]
    log_level: str = Field(default="INFO", pattern="^(DEBUG|INFO|WARNING|ERROR)$")

    @field_validator("origins")
    @classmethod
    def validate_origins(cls, origins: list[str]) -> list[str]:
        for origin in origins:
            url = urlsplit(origin)
            if (
                url.scheme not in ("http", "https")
                or url.hostname not in ("localhost", "127.0.0.1")
                or url.username
                or url.path
                or url.query
                or url.fragment
                or origin != f"{url.scheme}://{url.netloc}"
                or url.port == 0
            ):
                raise ValueError("Expected an explicit local HTTP origin")
        return origins

    @classmethod
    def from_env(cls) -> "Settings":
        return cls.model_validate(
            {
                "environment": os.getenv("STREAMX_ENV", "development"),
                "port": os.getenv("STREAMX_API_PORT", "8100"),
                "origins": os.getenv(
                    "STREAMX_ORIGINS", "http://127.0.0.1:3000,http://localhost:3000"
                ).split(","),
                "log_level": os.getenv("STREAMX_LOG_LEVEL", "INFO"),
            }
        )


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        raw_database_url = os.getenv("STREAMX_DATABASE_URL")
        db_engine = engine_for(raw_database_url) if raw_database_url else None
        app.state.database_engine = db_engine
        factory = sessionmaker(db_engine) if db_engine else None
        app.state.database_sessions = factory
        room_url = os.getenv("STREAMX_ROOMS_REDIS_URL")
        room_store = (
            Redis.from_url(
                room_url, socket_timeout=2, socket_connect_timeout=2, max_connections=12
            )
            if room_url
            else None
        )
        room_async_store = (
            AsyncRedis.from_url(
                room_url,
                decode_responses=True,
                socket_timeout=2,
                socket_connect_timeout=2,
                max_connections=64,
            )
            if room_url
            else None
        )
        app.state.room_store = room_store
        app.state.room_async_store = room_async_store
        maintenance = (
            asyncio.create_task(maintain_rooms(factory))
            if factory and room_url
            else None
        )
        app.state.ready = True
        logger.info('{"event":"startup"}')
        try:
            yield
        finally:
            app.state.ready = False
            if maintenance is not None:
                maintenance.cancel()
                with suppress(asyncio.CancelledError):
                    await maintenance
            if room_async_store is not None:
                await room_async_store.aclose()
            if room_store is not None:
                room_store.close()
            if db_engine is not None:
                db_engine.dispose()
            logger.info('{"event":"shutdown"}')

    app = FastAPI(
        title="streamX API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )

    app.include_router(router_for(config.origins))
    app.include_router(catalogue_router)
    app.include_router(playback_router_for(config.origins))
    app.include_router(library_router_for(config.origins))
    app.include_router(ingest_router_for(config.origins))
    app.include_router(live_router_for(config.origins))
    app.include_router(rooms_router_for(config.origins))

    def error(request: Request, status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse(
            status_code=status,
            content={
                "error": {
                    "code": code,
                    "message": message,
                    "request_id": request.state.request_id,
                }
            },
        )

    @app.middleware("http")
    async def identify(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.request_id = uuid4().hex
        account_path = request.url.path.startswith(
            (
                "/api/v1/auth/",
                "/api/v1/users/",
                "/api/v1/playback/",
                "/api/v1/library/",
                "/api/v1/admin/",
                "/api/v1/rooms",
                "/api/v1/live/",
            )
        )
        size = request.headers.get("content-length", "")
        try:
            if (
                account_path
                and (
                    request.method in {"POST", "PATCH"}
                    or (
                        request.method == "PUT"
                        and request.url.path.endswith("/progress")
                    )
                )
                and (
                    not size.isascii()
                    or not size.isdigit()
                    or len(size) > 4
                    or int(size) > 4096
                )
            ):
                response: Response = error(
                    request,
                    413,
                    "BODY_LIMIT",
                    "Account requests require a bounded body.",
                )
            else:
                response = await call_next(request)
        except SQLAlchemyError:
            logger.error("Database request failed (%s)", request.state.request_id)
            response = error(
                request, 503, "DATABASE_UNAVAILABLE", "Database temporarily unavailable"
            )
        except Exception:
            logger.error("API request failed (%s)", request.state.request_id)
            response = error(request, 500, "INTERNAL_ERROR", "Unexpected service error")
        response.headers["X-Request-ID"] = request.state.request_id
        if account_path or request.url.path.startswith("/api/v1/catalogue/"):
            response.headers["Cache-Control"] = "no-store"
        logger.log(
            getattr(logging, config.log_level),
            json.dumps(
                {
                    "event": "request",
                    "request_id": request.state.request_id,
                    "method": request.method,
                    "status": response.status_code,
                }
            ),
        )
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.origins,
        allow_methods=["GET"],
        allow_headers=["Accept"],
        expose_headers=["X-Request-ID"],
    )

    @app.exception_handler(AuthError)
    async def auth_error(request: Request, exc: AuthError) -> JSONResponse:
        response = error(request, exc.status, exc.code, exc.message)
        if exc.status == 429:
            response.headers["Retry-After"] = "60"
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        return error(request, exc.status_code, "HTTP_ERROR", "Resource unavailable")

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        return error(request, 422, "INVALID_REQUEST", "Request validation failed")

    @app.get("/health")
    @app.get("/api/v1/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "streamx-api"}

    @app.get("/api/v1/ready", response_model=None)
    def readiness(request: Request) -> JSONResponse:
        engine = request.app.state.database_engine
        state = "unconfigured"
        if engine is not None:
            state = "unavailable"
            try:
                with engine.connect() as connection:
                    connection.execute(text("SELECT 1"))
                    state = "migration_required"
                    if connection.scalar(
                        text("SELECT to_regclass('public.alembic_version')")
                    ):
                        revisions = connection.scalars(
                            text("SELECT version_num FROM public.alembic_version")
                        ).all()
                        if revisions == ["0014_live_guide_replay"]:
                            state = "ready"
            except SQLAlchemyError:
                state = "unavailable"
        return JSONResponse(
            status_code=200 if state == "ready" else 503,
            content={
                "status": "ready" if state == "ready" else "not_ready",
                "database": state,
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/v1/metadata")
    async def metadata() -> dict[str, str]:
        return {
            "version": app.version,
            "environment": config.environment,
            "milestone": "P1.1",
        }

    @app.get("/docs", include_in_schema=False)
    async def docs() -> HTMLResponse:
        from html import escape

        schema = app.openapi()
        paths = schema["paths"]
        operations = "".join(
            f"<details><summary>{escape(method.upper())} {escape(path)}</summary>"
            f'<p><a href="{escape(path, quote=True)}">Open JSON response</a></p>'
            f"<pre>{escape(json.dumps(operation, indent=2))}</pre></details>"
            for path, methods in paths.items()
            for method, operation in methods.items()
        )
        return HTMLResponse(
            '<!doctype html><html lang="en"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            "<title>streamX API · OpenAPI</title><style>"
            "body{background:#100e0f;color:#fff4ee;font:16px system-ui;max-width:960px;margin:4rem auto;padding:0 1rem}"
            "a{color:#ff9595}details{margin:1rem 0;padding:1rem;background:#251e21;border-radius:8px}"
            "summary{cursor:pointer}pre{white-space:pre-wrap}</style>"
            "<main><p>OPENAPI " + escape(schema["openapi"]) + "</p><h1>streamX API</h1>"
            "<p>Version "
            + escape(app.version)
            + ' · <a href="/openapi.json">OpenAPI JSON</a></p>'
            + operations
            + "</main></html>"
        )

    return app


app = create_app()
