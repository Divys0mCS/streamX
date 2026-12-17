"""Administrator-only catalogue and media ingestion."""

import asyncio
import hashlib
import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..auth.models import User
from ..auth.routes import active, now, resolve, unauthorized
from ..auth.security import AuthError, Cookies, csrf_for
from ..db.models import Episode, Industry, MediaAsset, Playable, Season, Title
from ..db.session import request_session
from ..media.models import MediaSource
from ..media.register import provenance, register_source
from ..media.s3 import S3Storage
from ..media.storage import MAX_SIZE, LocalStorage
from . import tmdb
from .catalogue import import_title, invalid
from .models import AdminChange, ImportedMetadata

Db = Annotated[Session, Depends(request_session)]
Page = Annotated[int, Query(ge=1, le=500)]
logger = logging.getLogger("uvicorn.error")


class ImportTitle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: tmdb.Kind
    provider_id: int = Field(ge=1, le=2_000_000_000)
    industry: str = Field(min_length=1, max_length=48)
    region: str = Field(default="US", pattern=r"^[A-Z]{2}$")
    season_page: int = Field(default=1, ge=1, le=60)


class EditTitle(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=180)
    synopsis: str = Field(max_length=8000)
    industry: str = Field(min_length=1, max_length=48)
    published: bool


class Attestation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    rights_holder: str = Field(min_length=1, max_length=180)
    license: str = Field(min_length=1, max_length=80)
    origin: str = Field(min_length=1, max_length=180)
    attribution: str = Field(default="", max_length=1000)
    confirmed: Literal[True]


def audit(db: Session, user: User, operation: str, target: UUID) -> None:
    db.add(AdminChange(actor_id=user.id, operation=operation, target_id=target))
    db.commit()


def router_for(origins: list[str]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/admin", tags=["Administration"])
    cookies = Cookies(origins)
    upload_slots = asyncio.Semaphore(2)

    def admin(request: Request, db: Session, write: bool = False) -> User:
        raw = cookies.cookie(request, cookies.session)
        if raw is None:
            raise unauthorized()
        if write:
            cookies.validate(request, csrf_for(raw))
        found = resolve(db, raw, lock=write)
        if found is None:
            raise unauthorized()
        login, user = found
        if write:
            db.refresh(login)
            if not active(login, user, now()):
                raise unauthorized()
        if user.role != "admin":
            raise AuthError(403, "FORBIDDEN", "Administrator access required.")
        return user

    @router.get("/inventory")
    def inventory(request: Request, db: Db, page: Page = 1) -> dict[str, object]:
        admin(request, db)
        titles = list(
            db.scalars(
                select(Title)
                .order_by(Title.name, Title.id)
                .offset((page - 1) * 20)
                .limit(21)
            )
        )
        return {
            "items": [
                {
                    "id": t.id,
                    "name": t.name,
                    "published": t.published,
                    "kind": t.kind,
                    "slug": t.slug,
                }
                for t in titles[:20]
            ],
            "has_next": len(titles) > 20,
            "industries": [
                {"id": i.slug, "name": i.name}
                for i in db.scalars(select(Industry).order_by(Industry.name).limit(100))
            ],
        }

    @router.get("/titles/{title_id}")
    def detail(
        title_id: UUID, request: Request, db: Db, page: Page = 1
    ) -> dict[str, object]:
        admin(request, db)
        title = db.get(Title, title_id)
        if not title:
            raise AuthError(404, "NOT_FOUND", "Title not found.")
        record = db.scalar(
            select(ImportedMetadata).where(ImportedMetadata.title_id == title_id)
        )
        playables = list(
            db.execute(
                select(Playable.id, Season.number, Episode.number, Episode.name)
                .outerjoin(Episode, Episode.id == Playable.episode_id)
                .outerjoin(Season, Season.id == Episode.season_id)
                .where(or_(Playable.movie_id == title_id, Season.title_id == title_id))
                .order_by(Season.number, Episode.number, Playable.id)
                .offset((page - 1) * 50)
                .limit(51)
            )
        )
        keys = [row[0] for row in playables[:50]]
        media = db.execute(
            select(MediaSource, MediaAsset.status)
            .outerjoin(MediaAsset, MediaAsset.id == MediaSource.asset_id)
            .where(MediaSource.playable_id.in_(keys))
            .order_by(MediaSource.priority, MediaSource.id)
            .limit(250)
        )
        return {
            "id": title.id,
            "name": title.name,
            "synopsis": title.synopsis,
            "industry": title.industry,
            "published": title.published,
            "slug": title.slug,
            "kind": title.kind,
            "provider": (
                {
                    "id": record.provider_id,
                    "kind": record.kind,
                    "refreshed_at": record.refreshed_at,
                    "metadata": record.details,
                }
                if record
                else None
            ),
            "playables": [
                {
                    "id": row[0],
                    "label": f"S{row[1]} E{row[2]} — {row[3]}"
                    if row[1]
                    else title.name,
                }
                for row in playables[:50]
            ],
            "has_next": len(playables) > 50,
            "sources": [
                {
                    "id": s.id,
                    "playable_id": s.playable_id,
                    "kind": s.kind,
                    "provider": s.provider,
                    "enabled": s.enabled,
                    "rights": s.rights,
                    "holder": s.rights_holder,
                    "origin": s.origin,
                    "license": s.license_type,
                    "attribution": s.attribution,
                    "expired": s.rights_expires_at is not None
                    and s.rights_expires_at <= now(),
                    "territory": s.territory,
                    "verified_at": s.verified_at,
                    "validation": status
                    or ("approved reference" if s.enabled else "disabled"),
                }
                for s, status in media
            ],
        }

    @router.patch("/titles/{title_id}")
    def edit(
        title_id: UUID, body: EditTitle, request: Request, db: Db
    ) -> dict[str, UUID]:
        user = admin(request, db, True)
        title = db.get(Title, title_id, with_for_update=True)
        if not title:
            raise AuthError(404, "NOT_FOUND", "Title not found.")
        if db.get(Industry, body.industry) is None:
            raise invalid("Select a supported explicit industry.")
        operation = "edit_title"
        if title.published != body.published:
            operation = "publish_title" if body.published else "unpublish_title"
        title.name, title.synopsis, title.industry, title.published = (
            body.name,
            body.synopsis,
            body.industry,
            body.published,
        )
        audit(db, user, operation, title_id)
        return {"id": title_id}

    @router.get("/tmdb")
    def discover(
        request: Request,
        db: Db,
        kind: tmdb.Kind = "movie",
        feed: tmdb.Feed = "search",
        query: Annotated[str, Query(max_length=120)] = "",
        page: Page = 1,
    ) -> tmdb.JSON:
        admin(request, db)
        db.rollback()
        if feed == "search" and not query.strip():
            raise invalid("Enter a search term.")
        return tmdb.discover(kind, feed, query.strip(), page)

    @router.post("/tmdb")
    def import_metadata(
        body: ImportTitle, request: Request, db: Db
    ) -> dict[str, object]:
        admin(request, db, True)
        db.rollback()
        try:
            data, seasons, more = tmdb.details(
                body.kind, body.provider_id, body.season_page
            )
            user = admin(request, db, True)
            title = import_title(
                db,
                body.kind,
                body.provider_id,
                body.industry,
                body.region,
                data,
                seasons,
            )
        except (ValueError, TypeError, AttributeError, KeyError):
            raise invalid() from None
        result = {"id": title.id, "more_seasons": more}
        audit(db, user, "import_tmdb", title.id)
        return result

    @router.delete("/sources/{source_id}")
    def revoke(source_id: UUID, request: Request, db: Db) -> dict[str, UUID]:
        user = admin(request, db, True)
        source = db.get(MediaSource, source_id, with_for_update=True)
        if not source:
            raise AuthError(404, "NOT_FOUND", "Media source not found.")
        source.enabled = False
        source.rights = "revoked"
        audit(db, user, "revoke_source", source.id)
        return {"id": source_id}

    def store(
        request: Request,
        db: Session,
        playable: UUID,
        path: Path,
        rights: dict[str, str],
        backend: str,
    ) -> UUID:
        user = admin(request, db, True)
        if db.get(Playable, playable) is None:
            raise AuthError(404, "NOT_FOUND", "Playable not found.")
        object_store = S3Storage() if backend == "s3" else None
        written: list[str] = []
        try:
            source = register_source(
                db,
                playable,
                "local_mp4",
                path,
                rights,
                object_storage=object_store,
                written_objects=written,
            )
            audit(db, user, "register_source", source)
            return source
        except Exception:
            db.rollback()
            for key in written:
                try:
                    if object_store:
                        object_store.delete(key)
                    else:
                        LocalStorage.configured().path(key).unlink(missing_ok=True)
                except (OSError, ValueError):
                    logger.warning("Private object cleanup failed")
            raise

    @router.put("/uploads/{playable_id}")
    async def upload(
        playable_id: UUID,
        request: Request,
        db: Db,
        backend: Literal["local", "s3"] = "local",
    ) -> dict[str, object]:
        await run_in_threadpool(admin, request, db, True)
        await run_in_threadpool(db.rollback)
        length = request.headers.get("content-length", "")
        if (
            not length.isascii()
            or not length.isdigit()
            or len(length) > 9
            or not 0 < int(length) <= MAX_SIZE
        ):
            raise AuthError(413, "UPLOAD_LIMIT", "A length of 1–128 MiB is required.")
        if request.headers.get("content-type") not in {
            "video/mp4",
            "application/octet-stream",
        }:
            raise AuthError(415, "UPLOAD_TYPE", "Upload an authorized MP4.")
        metadata = request.headers.get("x-streamx-provenance", "")
        if not metadata or len(metadata) > 4096:
            raise invalid("Provide a rights attestation.")
        try:
            body = Attestation.model_validate(json.loads(metadata))
            rights = provenance(
                body.rights_holder, body.license, body.attribution, body.origin
            )
        except (ValidationError, ValueError):
            raise invalid("Provide a valid rights attestation.") from None
        if upload_slots.locked():
            raise AuthError(429, "UPLOAD_BUSY", "Other uploads are running.")
        async with upload_slots:
            with TemporaryDirectory(prefix="streamx-upload-") as folder:
                path = Path(folder) / "source.mp4"
                digest = hashlib.sha256()
                size = 0
                try:
                    async with asyncio.timeout(90):
                        with path.open("wb") as stream:
                            async for chunk in request.stream():
                                size += len(chunk)
                                if size > int(length):
                                    raise invalid("Upload length did not match.")
                                digest.update(chunk)
                                await run_in_threadpool(stream.write, chunk)
                except TimeoutError:
                    raise AuthError(
                        408, "UPLOAD_TIMEOUT", "Upload timed out."
                    ) from None
                if size != int(length):
                    raise invalid("Upload length did not match.")
                checksum = digest.hexdigest()
                expected = request.headers.get("x-content-sha256")
                if expected is not None and expected != checksum:
                    raise invalid("Upload checksum did not match.")
                try:
                    source = await run_in_threadpool(
                        store, request, db, playable_id, path, rights, backend
                    )
                except (ValueError, OSError):
                    raise invalid(
                        "Media validation or configured storage failed."
                    ) from None
                return {"id": source, "sha256": checksum}

    return router
