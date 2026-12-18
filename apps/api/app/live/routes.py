"""Live channel administration and authenticated HLS delivery."""

from datetime import datetime, timedelta
from secrets import token_urlsafe
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth.routes import now, resolve, unauthorized
from ..auth.security import AuthError, Cookies
from ..db.session import request_session
from ..ingest.routes import audit, require_admin
from ..media.storage import deliver
from .models import Broadcast, Channel
from .service import artifact, channels, digest, finish, is_live

Db = Annotated[Session, Depends(request_session)]


class ChannelInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=48)
    published: bool = False


class Schedule(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    authorized: Literal[True]
    rights_note: str = Field(min_length=3, max_length=300)


class ChannelView(BaseModel):
    id: UUID
    slug: str
    name: str
    published: bool
    status: str
    broadcast_id: UUID | None


class Credential(BaseModel):
    broadcast_id: UUID
    stream_key: str
    publish_before: datetime


def missing() -> AuthError:
    return AuthError(404, "LIVE_UNAVAILABLE", "Live content unavailable.")


def view(channel: Channel, broadcast: Broadcast | None) -> ChannelView:
    status = broadcast.status if broadcast else "offline"
    if status == "live" and not is_live(broadcast):
        status = "offline"
    if (
        broadcast
        and status == "scheduled"
        and not broadcast.claimed_at
        and broadcast.publish_before <= now()
    ):
        status = "offline"
    return ChannelView(
        id=channel.id,
        slug=channel.slug,
        name=channel.name,
        published=channel.published,
        status=status,
        broadcast_id=broadcast.id if broadcast else None,
    )


def router_for(origins: list[str]) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["Live"])
    cookies = Cookies(origins)

    @router.get("/live/channels")
    def discover(db: Db) -> list[ChannelView]:
        return [view(channel, broadcast) for channel, broadcast in channels(db, True)]

    @router.get("/admin/live/channels")
    def inventory(request: Request, db: Db) -> list[ChannelView]:
        require_admin(cookies, request, db)
        return [view(channel, broadcast) for channel, broadcast in channels(db, False)]

    @router.post("/admin/live/channels", status_code=201)
    def create(body: ChannelInput, request: Request, db: Db) -> ChannelView:
        user = require_admin(cookies, request, db, True)
        if (db.scalar(select(func.count()).select_from(Channel)) or 0) >= 50:
            raise AuthError(
                409, "LIVE_CHANNEL_LIMIT", "The live channel limit has been reached."
            )
        channel = Channel(**body.model_dump())
        db.add(channel)
        try:
            db.flush()
        except IntegrityError:
            raise AuthError(
                409, "LIVE_SLUG", "This channel slug already exists."
            ) from None
        result = view(channel, None)
        audit(db, user, "create_live_channel", channel.id)
        return result

    @router.post("/admin/live/channels/{identifier}")
    def edit(
        identifier: UUID, body: ChannelInput, request: Request, db: Db
    ) -> ChannelView:
        user = require_admin(cookies, request, db, True)
        channel = db.get(Channel, identifier, with_for_update=True)
        if channel is None:
            raise missing()
        channel.name, channel.slug, channel.published = (
            body.name,
            body.slug,
            body.published,
        )
        try:
            db.flush()
        except IntegrityError:
            raise AuthError(
                409, "LIVE_SLUG", "This channel slug already exists."
            ) from None
        row = db.scalar(
            select(Broadcast)
            .where(Broadcast.channel_id == identifier)
            .order_by(Broadcast.created_at.desc(), Broadcast.id.desc())
            .limit(1)
        )
        result = view(channel, row)
        audit(db, user, "edit_live_channel", identifier)
        return result

    @router.post("/admin/live/channels/{identifier}/broadcast", status_code=201)
    def schedule(
        identifier: UUID, body: Schedule, request: Request, db: Db
    ) -> Credential:
        user = require_admin(cookies, request, db, True)
        if db.get(Channel, identifier) is None:
            raise missing()
        key = token_urlsafe(32)
        row = Broadcast(
            channel_id=identifier,
            rights_note=body.rights_note,
            publish_before=now() + timedelta(minutes=10),
            credential_digest=digest(key),
        )
        db.add(row)
        try:
            db.flush()
        except IntegrityError:
            raise AuthError(
                409, "LIVE_BUSY", "Stop the current scheduled or live broadcast first."
            ) from None
        result = Credential(
            broadcast_id=row.id, stream_key=key, publish_before=row.publish_before
        )
        audit(db, user, "schedule_live", row.id)
        return result

    @router.delete("/admin/live/broadcasts/{identifier}", status_code=204)
    def revoke(identifier: UUID, request: Request, db: Db) -> Response:
        user = require_admin(cookies, request, db, True)
        row = db.get(Broadcast, identifier, with_for_update=True)
        if row is None:
            raise missing()
        if row.status in ("scheduled", "live"):
            finish(row, "offline")
            audit(db, user, "stop_live", identifier)
        return Response(status_code=204)

    @router.get("/live/broadcasts/{identifier}/{name}")
    def media(identifier: UUID, name: str, request: Request, db: Db) -> Response:
        if resolve(db, cookies.cookie(request, cookies.session)) is None:
            raise unauthorized()
        row = db.get(Broadcast, identifier)
        if row is None or not is_live(row):
            raise missing()
        channel = db.get(Channel, row.channel_id)
        if not channel or not channel.published:
            raise missing()
        db.rollback()
        try:
            file, size = artifact(identifier, name)
        except (OSError, ValueError):
            raise missing() from None
        return deliver(
            file,
            size,
            None,
            False,
            "application/vnd.apple.mpegurl" if name.endswith(".m3u8") else "video/mp2t",
        )

    return router
