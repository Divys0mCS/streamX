"""Playback control, session validation and protected MP4 and HLS."""

from datetime import datetime, timedelta
from typing import Annotated, Literal, cast
from uuid import UUID


from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from ..auth.models import LoginSession, User
from ..auth.routes import IDLE, active, now, resolve, unauthorized
from ..auth.security import AuthError, Cookies, csrf_for
from ..db.models import MediaAsset
from ..db.session import request_session
from ..jobs.models import MediaJob, RenditionSet
from ..library import Progress, SaveProgress, progress
from .adaptive import MASTER, MAX_ARTIFACT_SIZE, OBJECT, local_object
from .hls import MANIFEST, deliver_hls, playlist
from .models import MediaSource, PlaybackSession
from .providers import capabilities, checked_remote
from .resolver import find
from .s3 import S3Storage
from .storage import LocalStorage, deliver

Db = Annotated[Session, Depends(request_session)]


class CreatePlayback(BaseModel):
    model_config = ConfigDict(extra="forbid")
    playable_id: UUID


SourceKind = Literal["local_mp4", "remote_mp4", "local_hls", "remote_hls"]


class Playback(BaseModel):
    id: UUID
    source_type: SourceKind
    player: Literal["native_mp4", "hls", "adaptive_hls"]
    playback_available: Literal[True] = True
    expires_at: datetime
    reference: str
    capabilities: dict[str, bool]
    attribution: str


def missing() -> AuthError:
    return AuthError(404, "PLAYBACK_UNAVAILABLE", "Playback is unavailable.")


def descriptor(db: Session, session: PlaybackSession, source: MediaSource) -> Playback:
    kind = cast(SourceKind, source.kind)
    hls = kind.endswith("_hls")
    adaptive = session.rendition_set_id is not None
    features = capabilities(kind)
    if adaptive:
        package = RenditionSet.manifest["hls"]
        tracks = db.execute(
            select(
                package["video_tracks"].as_integer(),
                package["audio_tracks"].as_integer(),
                package["subtitle_tracks"].as_integer(),
            )
            .join(MediaJob, RenditionSet.job_id == MediaJob.id)
            .where(
                RenditionSet.id == session.rendition_set_id,
                RenditionSet.status == "ready",
                MediaJob.source_id == source.id,
            )
        ).one_or_none()
        if tracks is None or not tracks[0]:
            raise missing()
        features.update(
            quality=tracks[0] > 1,
            multiple_audio=(tracks[1] or 0) > 1,
            subtitles=(tracks[2] or 0) > 0,
        )
        reference = f"/playback-api/{session.id}/abr/{MASTER}"
    elif kind.startswith("local_"):
        suffix = f"hls/{MANIFEST}" if hls else "media"
        reference = f"/playback-api/{session.id}/{suffix}"
    else:
        reference = checked_remote(source.provider, source.external_ref, kind)
    return Playback(
        id=session.id,
        source_type=kind,
        player="adaptive_hls" if adaptive else "hls" if hls else "native_mp4",
        expires_at=session.expires_at,
        reference=reference,
        capabilities=features,
        attribution=source.attribution,
    )


def usable(source: MediaSource, key: str | None) -> bool:
    try:
        if source.kind.startswith("local_"):
            if not key:
                return False
            if source.provider == "s3-private":
                S3Storage().size(key)
            else:
                storage = LocalStorage.configured()
                if source.kind == "local_hls":
                    playlist(storage.path(key).with_suffix(".hls"))
                else:
                    storage.size(key)
        else:
            checked_remote(source.provider, source.external_ref, source.kind)
    except (OSError, ValueError):
        return False
    return True


def expiry(stamp: datetime, login: LoginSession, source: MediaSource) -> datetime:
    return min(
        stamp + timedelta(minutes=20),
        login.expires_at,
        login.last_active_at + IDLE,
        source.rights_expires_at or login.expires_at,
    )


def router_for(origins: list[str]) -> APIRouter:
    cookies = Cookies(origins)
    router = APIRouter(prefix="/api/v1/playback", tags=["Playback"])

    def identify(
        request: Request, db: Session, write: bool = False
    ) -> tuple[LoginSession, User]:
        raw = cookies.cookie(request, cookies.session)
        if raw is None:
            raise unauthorized()
        if write:
            cookies.validate(request, csrf_for(raw))
        context = resolve(db, raw, lock=write)
        if context is None:
            raise unauthorized()
        login, user = context
        if write:
            db.refresh(login)
            if not active(login, user, now()):
                raise unauthorized()
        return login, user

    def owned(
        request: Request, db: Session, id: UUID, write: bool = False
    ) -> tuple[PlaybackSession, LoginSession]:
        login, user = identify(request, db, write)
        row = db.scalar(
            select(PlaybackSession).where(
                PlaybackSession.id == id,
                PlaybackSession.login_id == login.id,
                PlaybackSession.user_id == user.id,
                PlaybackSession.revoked_at.is_(None),
                PlaybackSession.expires_at > now(),
            )
        )
        if row is None:
            raise missing()
        return row, login

    @router.post("/sessions", status_code=201)
    def create(body: CreatePlayback, request: Request, db: Db) -> Playback:
        login, user = identify(request, db, True)
        options = find(db, playable=body.playable_id)
        source = next(
            (candidate for candidate, key in options if usable(candidate, key)), None
        )
        if source is None:
            raise missing()
        stamp = now()
        expired = (
            select(PlaybackSession.id)
            .where(
                PlaybackSession.login_id == login.id,
                or_(
                    PlaybackSession.expires_at <= stamp,
                    PlaybackSession.revoked_at.is_not(None),
                ),
            )
            .limit(100)
        )
        db.execute(delete(PlaybackSession).where(PlaybackSession.id.in_(expired)))
        from sqlalchemy import func

        if (
            db.scalar(
                select(func.count())
                .select_from(PlaybackSession)
                .where(PlaybackSession.login_id == login.id)
            )
            or 0
        ) >= 24:
            raise AuthError(
                429,
                "PLAYBACK_LIMIT",
                "Close a playback session before opening another.",
            )
        batch = None
        if source.kind == "local_mp4":
            batch = db.scalar(
                select(RenditionSet.id)
                .join(MediaJob)
                .where(
                    MediaJob.source_id == source.id,
                    RenditionSet.status == "ready",
                    RenditionSet.manifest["hls"].as_string().is_not(None),
                )
                .order_by(RenditionSet.cleanup_at.desc(), RenditionSet.id.desc())
                .limit(1)
            )
        row = PlaybackSession(
            rendition_set_id=batch,
            login_id=login.id,
            user_id=user.id,
            source_id=source.id,
            created_at=stamp,
            expires_at=expiry(stamp, login, source),
        )
        db.add(row)
        db.flush()
        result = descriptor(db, row, source)
        db.commit()
        return result

    @router.get("/sessions/{id}")
    def get(id: UUID, request: Request, db: Db) -> Playback:
        row, _ = owned(request, db, id)
        options = find(db, source=row.source_id)
        if not options or not usable(*options[0]):
            raise missing()
        return descriptor(db, row, options[0][0])

    def progress_source(
        request: Request, db: Session, id: UUID, write: bool
    ) -> tuple[PlaybackSession, UUID, int]:
        row, _ = owned(request, db, id, write)
        options = find(db, source=row.source_id)
        if not options or not usable(*options[0]):
            raise missing()
        source = options[0][0]
        asset = db.get(MediaAsset, source.asset_id) if source.asset_id else None
        duration = asset.duration_ms if asset else source.verified_duration_ms
        if not capabilities(source.kind)["events"] or not duration:
            raise missing()
        return row, source.playable_id, duration

    @router.get("/sessions/{id}/progress")
    def read_progress(id: UUID, request: Request, db: Db) -> Progress:
        row, playable, duration = progress_source(request, db, id, False)
        return progress(db, row.user_id, playable, duration)

    @router.put("/sessions/{id}/progress")
    def write_progress(
        id: UUID, body: SaveProgress, request: Request, db: Db
    ) -> Progress:
        row, playable, duration = progress_source(request, db, id, True)
        result = progress(db, row.user_id, playable, duration, body)
        db.commit()
        return result

    @router.post("/sessions/{id}/renew")
    def renew(id: UUID, request: Request, db: Db) -> Playback:
        row, login = owned(request, db, id, True)
        options = find(db, source=row.source_id)
        if not options or not usable(*options[0]):
            raise missing()
        source = options[0][0]
        stamp = now()
        deadline = expiry(stamp, login, source)
        if row.expires_at <= stamp or deadline <= stamp:
            raise missing()
        row.expires_at = deadline
        result = descriptor(db, row, source)
        db.commit()
        return result

    @router.delete("/sessions/{id}", status_code=204)
    def revoke(id: UUID, request: Request, db: Db) -> Response:
        row, _ = owned(request, db, id, True)
        row.revoked_at = now()
        db.commit()
        return Response(status_code=204)

    @router.get(
        "/sessions/{id}/media", response_model=None, operation_id="get_playback_media"
    )
    @router.head(
        "/sessions/{id}/media", response_model=None, operation_id="head_playback_media"
    )
    def media(id: UUID, request: Request, db: Db) -> Response:
        row, _ = owned(request, db, id)
        options = find(db, source=row.source_id)
        if not options or options[0][0].kind != "local_mp4" or not options[0][1]:
            raise missing()
        key = options[0][1]
        ranges = request.headers.getlist("range")
        header = ranges[0] if len(ranges) == 1 else ("," if ranges else None)
        provider = options[0][0].provider
        # Release the connection before streaming. New requests reauthorize.
        db.rollback()
        try:
            if provider == "s3-private":
                return S3Storage().deliver(key, header, request.method == "HEAD")
            file, size = LocalStorage.configured().open(key)
        except (OSError, ValueError):
            raise missing() from None
        return deliver(file, size, header, request.method == "HEAD")

    @router.get("/sessions/{id}/hls/{name}", operation_id="get_playback_hls")
    @router.head("/sessions/{id}/hls/{name}", operation_id="head_playback_hls")
    def hls(id: UUID, name: str, request: Request, db: Db) -> Response:
        row, _ = owned(request, db, id)
        options = find(db, source=row.source_id)
        if not options or options[0][0].kind != "local_hls" or not options[0][1]:
            raise missing()
        key = options[0][1]
        db.rollback()
        ranges = request.headers.getlist("range")
        header = ranges[0] if len(ranges) == 1 else ("," if ranges else None)
        try:
            folder = LocalStorage.configured().path(key).with_suffix(".hls")
            return deliver_hls(folder, name, header, request.method == "HEAD")
        except (OSError, ValueError):
            raise missing() from None

    @router.get("/sessions/{id}/abr/{name}", operation_id="get_playback_adaptive")
    @router.head("/sessions/{id}/abr/{name}", operation_id="head_playback_adaptive")
    def adaptive_media(id: UUID, name: str, request: Request, db: Db) -> Response:
        row, _ = owned(request, db, id)
        if (
            row.rendition_set_id is None
            or not OBJECT.fullmatch(name)
            or not find(db, source=row.source_id)
        ):
            raise missing()
        entry = db.execute(
            select(
                RenditionSet.backend,
                RenditionSet.manifest["hls"]["objects"][name].as_integer(),
            )
            .join(MediaJob)
            .where(
                RenditionSet.id == row.rendition_set_id,
                RenditionSet.status == "ready",
                MediaJob.source_id == row.source_id,
            )
        ).one_or_none()
        if entry is None:
            raise missing()
        backend, size = entry
        if size is None or not 0 < size <= MAX_ARTIFACT_SIZE:
            raise missing()
        token = row.rendition_set_id.hex
        db.rollback()
        ranges = request.headers.getlist("range")
        header = ranges[0] if len(ranges) == 1 else ("," if ranges else None)
        head = request.method == "HEAD"
        try:
            if backend == "s3":
                return S3Storage().deliver(
                    f"{token}/{name}", header, head, area="adaptive", expected_size=size
                )
            folder = LocalStorage.configured().root / ".renditions" / token / "hls"
            return local_object(folder, name, size, header, head)
        except (OSError, ValueError):
            raise missing() from None

    return router
