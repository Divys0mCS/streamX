"""Administrator-only catalogue and media ingestion."""

import asyncio
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from ..auth.models import User
from ..auth.routes import active, now, resolve, unauthorized
from ..auth.security import AuthError, Cookies, csrf_for
from ..db.models import Episode, Industry, MediaAsset, Playable, Season, Title
from ..db.session import request_session
from ..jobs.models import MediaJob, RenditionSet
from ..jobs.service import cleanup, finish
from ..jobs.staging import path_for
from ..jobs.transcode import configured_heights
from ..media.models import MediaSource
from ..media.register import provenance
from ..media.storage import MAX_SIZE
from . import tmdb
from .catalogue import import_title, invalid
from .models import AdminChange, ImportedMetadata

Db = Annotated[Session, Depends(request_session)]
Page = Annotated[int, Query(ge=1, le=500)]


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


def require_admin(
    cookies: Cookies, request: Request, db: Session, write: bool = False
) -> User:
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


def admit_job(
    db: Session,
    user: User,
    identifier: UUID,
    playable: UUID,
    path: Path,
    rights: dict[str, str],
    backend: str,
    size: int,
    checksum: str,
    heights: list[int] | None = None,
) -> MediaJob:
    if db.get(Playable, playable) is None:
        raise AuthError(404, "NOT_FOUND", "Playable not found.")
    # Serialize quota admission across API processes.
    db.execute(text("SELECT pg_advisory_xact_lock(22002)"))
    count, reserved = db.execute(
        select(func.count(), func.coalesce(func.sum(MediaJob.size), 0)).where(
            MediaJob.status.in_(("queued", "running", "dead"))
        )
    ).one()
    if count >= 128 or int(reserved) + size > 1024**3:
        raise AuthError(
            429, "JOB_QUOTA", "Staging quota reached. Retry or discard failed jobs."
        )
    os.replace(path, path_for(identifier))
    job = MediaJob(
        id=identifier,
        actor_id=user.id,
        playable_id=playable,
        rights=rights,
        backend=backend,
        size=size,
        sha256=checksum,
        rendition_heights=heights,
        available_at=now(),
    )
    db.add(job)
    db.flush()
    return job


def router_for(origins: list[str]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/admin", tags=["Administration"])
    cookies = Cookies(origins)
    upload_slots = asyncio.Semaphore(2)

    def admin(request: Request, db: Session, write: bool = False) -> User:
        return require_admin(cookies, request, db, write)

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

    def job_view(
        job: MediaJob, manifest: dict[str, object] | None = None
    ) -> dict[str, object]:
        return {
            "id": job.id,
            "playable_id": job.playable_id,
            "status": job.status,
            "attempts": job.attempts,
            "progress": job.progress,
            "error": job.error,
            "source_id": job.source_id,
            "sha256": job.sha256,
            "rendition_heights": job.rendition_heights,
            "renditions": manifest,
        }

    @router.get("/jobs")
    def jobs(request: Request, db: Db, page: Page = 1) -> dict[str, object]:
        admin(request, db)
        rows = list(
            db.execute(
                select(MediaJob, RenditionSet.manifest)
                .outerjoin(
                    RenditionSet,
                    (RenditionSet.job_id == MediaJob.id)
                    & (RenditionSet.status == "ready"),
                )
                .order_by(MediaJob.created_at.desc(), MediaJob.id)
                .offset((page - 1) * 20)
                .limit(21)
            )
        )
        return {
            "items": [job_view(job, manifest) for job, manifest in rows[:20]],
            "has_next": len(rows) > 20,
        }

    @router.get("/jobs/{job_id}")
    def job_detail(job_id: UUID, request: Request, db: Db) -> dict[str, object]:
        admin(request, db)
        job = db.get(MediaJob, job_id)
        if job is None:
            raise AuthError(404, "NOT_FOUND", "Media job not found.")
        manifest = db.scalar(
            select(RenditionSet.manifest).where(
                RenditionSet.job_id == job_id, RenditionSet.status == "ready"
            )
        )
        return job_view(job, manifest)

    @router.post("/jobs/{job_id}/{action}")
    def change_job(
        job_id: UUID, action: Literal["cancel", "retry"], request: Request, db: Db
    ) -> dict[str, object]:
        user = admin(request, db, True)
        job = db.get(MediaJob, job_id, with_for_update=True)
        if job is None:
            raise AuthError(404, "NOT_FOUND", "Media job not found.")
        if action == "cancel":
            if job.status == "cancelled":
                return job_view(job)
            if job.status not in {"queued", "running", "dead"}:
                raise AuthError(409, "JOB_STATE", "This job has already completed.")
            finish(job, "cancelled")
        else:
            if job.status != "dead" or not path_for(job.id).is_file():
                raise AuthError(
                    409,
                    "JOB_STATE",
                    "Only failed jobs with staged media can be retried.",
                )
            finish(job, "queued")
            job.actor_id = user.id
            job.attempts = job.progress = 0
            job.available_at = now()
        result = job_view(job)
        audit(db, user, action + "_job", job.id)
        if action == "cancel":
            cleanup(job_id)
        return result

    def enqueue(
        request: Request,
        db: Session,
        identifier: UUID,
        playable: UUID,
        path: Path,
        rights: dict[str, str],
        backend: str,
        size: int,
        checksum: str,
        heights: list[int] | None,
    ) -> dict[str, object]:
        user = admin(request, db, True)
        job = admit_job(
            db,
            user,
            identifier,
            playable,
            path,
            rights,
            backend,
            size,
            checksum,
            heights,
        )
        result = job_view(job)
        audit(db, user, "queue_source", identifier)
        return result

    @router.put("/uploads/{playable_id}", status_code=202)
    async def upload(
        playable_id: UUID,
        request: Request,
        db: Db,
        backend: Literal["local", "s3"] = "local",
        transcode: bool = False,
    ) -> dict[str, object]:
        await run_in_threadpool(admin, request, db, True)
        await run_in_threadpool(db.rollback)
        try:
            heights = configured_heights() if transcode else None
        except ValueError:
            raise AuthError(
                503, "RENDITION_CONFIG", "Rendition profiles are not configured."
            ) from None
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
        identifier = uuid4()
        try:
            destination = path_for(identifier)
        except (OSError, ValueError):
            raise AuthError(
                503, "STAGING_UNAVAILABLE", "Private job staging is unavailable."
            ) from None
        async with upload_slots:
            with TemporaryDirectory(
                prefix=".partial-", dir=destination.parent
            ) as folder:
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
                            await run_in_threadpool(stream.flush)
                            await run_in_threadpool(os.fsync, stream.fileno())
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
                return await run_in_threadpool(
                    enqueue,
                    request,
                    db,
                    identifier,
                    playable_id,
                    path,
                    rights,
                    backend,
                    size,
                    checksum,
                    heights,
                )

    return router
