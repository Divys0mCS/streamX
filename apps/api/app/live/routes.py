"""Live channel administration and authenticated HLS delivery."""

import hashlib
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from secrets import token_urlsafe
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth.routes import now, resolve, unauthorized
from ..auth.security import AuthError, Cookies
from ..db.session import request_session
from ..ingest.routes import Attestation, admit_job, audit, require_admin
from ..jobs.staging import path_for
from ..media.register import provenance
from ..media.storage import deliver
from .models import Broadcast, Channel, Program
from .replay import MAX_REPLAY_BYTES, archive_path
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
    archive_replay: bool = False


class ChannelView(BaseModel):
    id: UUID
    slug: str
    name: str
    published: bool
    status: str
    broadcast_id: UUID | None
    archive_until: datetime | None = None
    replay_job_id: UUID | None = None


class ProgramInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    starts_at: AwareDatetime
    ends_at: AwareDatetime


class ProgramView(ProgramInput):
    model_config = ConfigDict(from_attributes=True)
    id: UUID


class ReplayApproval(Attestation):
    playable_id: UUID


class Credential(BaseModel):
    broadcast_id: UUID
    stream_key: str
    publish_before: datetime


def missing() -> AuthError:
    return AuthError(404, "LIVE_UNAVAILABLE", "Live content unavailable.")


def view(
    channel: Channel, broadcast: Broadcast | None, admin: bool = False
) -> ChannelView:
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
        archive_until=broadcast.archive_until if broadcast and admin else None,
        replay_job_id=broadcast.replay_job_id if broadcast and admin else None,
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
        return [
            view(channel, broadcast, True) for channel, broadcast in channels(db, False)
        ]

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
            archive_requested=body.archive_replay,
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

    def guide(db: Session, channel_id: UUID, admin: bool) -> list[ProgramView]:
        channel = db.get(Channel, channel_id)
        if not channel or (not admin and not channel.published):
            raise missing()
        stamp = now()
        query = select(Program).where(Program.channel_id == channel_id)
        if not admin:
            query = query.where(
                Program.ends_at > stamp, Program.starts_at < stamp + timedelta(hours=24)
            )
        return [
            ProgramView.model_validate(row)
            for row in db.scalars(query.order_by(Program.starts_at).limit(100))
        ]

    @router.get("/live/channels/{channel_id}/guide")
    def public_guide(channel_id: UUID, db: Db) -> list[ProgramView]:
        return guide(db, channel_id, False)

    @router.get("/admin/live/channels/{channel_id}/programs")
    def programs(channel_id: UUID, request: Request, db: Db) -> list[ProgramView]:
        require_admin(cookies, request, db)
        return guide(db, channel_id, True)

    @router.post("/admin/live/channels/{channel_id}/programs", status_code=201)
    def add_program(
        channel_id: UUID, body: ProgramInput, request: Request, db: Db
    ) -> ProgramView:
        user = require_admin(cookies, request, db, True)
        if db.get(Channel, channel_id, with_for_update=True) is None:
            raise missing()
        stamp = now()
        if not timedelta(0) < body.ends_at - body.starts_at <= timedelta(
            hours=24
        ) or not stamp - timedelta(days=1) <= body.starts_at <= stamp + timedelta(
            days=30
        ):
            raise AuthError(
                422,
                "INVALID_PROGRAM",
                "Use an ordered program interval within the scheduling horizon.",
            )
        db.execute(
            delete(Program).where(
                Program.channel_id == channel_id,
                Program.ends_at < stamp - timedelta(days=7),
            )
        )
        if db.scalar(
            select(Program.id)
            .where(
                Program.channel_id == channel_id,
                Program.starts_at < body.ends_at,
                Program.ends_at > body.starts_at,
            )
            .limit(1)
        ):
            raise AuthError(
                409, "PROGRAM_OVERLAP", "The program overlaps an existing schedule."
            )
        if (
            db.scalar(
                select(func.count())
                .select_from(Program)
                .where(Program.channel_id == channel_id)
            )
            or 0
        ) >= 100:
            raise AuthError(409, "PROGRAM_LIMIT", "The channel schedule is full.")
        row = Program(channel_id=channel_id, **body.model_dump())
        db.add(row)
        db.flush()
        result = ProgramView.model_validate(row)
        audit(db, user, "schedule_program", row.id)
        return result

    @router.delete(
        "/admin/live/channels/{channel_id}/programs/{program_id}", status_code=204
    )
    def delete_program(
        channel_id: UUID, program_id: UUID, request: Request, db: Db
    ) -> Response:
        user = require_admin(cookies, request, db, True)
        channel = db.get(Channel, channel_id, with_for_update=True)
        row = db.get(Program, program_id)
        if not channel or not row or row.channel_id != channel_id:
            raise missing()
        db.delete(row)
        audit(db, user, "remove_program", program_id)
        return Response(status_code=204)

    @router.get("/admin/live/replays")
    def archives(request: Request, db: Db) -> list[ChannelView]:
        require_admin(cookies, request, db)
        rows = db.execute(
            select(Channel, Broadcast)
            .join(Broadcast)
            .where(Broadcast.archive_until > now(), Broadcast.replay_job_id.is_(None))
            .order_by(Broadcast.archive_until)
            .limit(50)
        )
        return [view(channel, broadcast, True) for channel, broadcast in rows]

    @router.post("/admin/live/broadcasts/{identifier}/replay", status_code=202)
    def approve_replay(
        identifier: UUID, body: ReplayApproval, request: Request, db: Db
    ) -> dict[str, UUID]:
        user = require_admin(cookies, request, db, True)
        row = db.get(Broadcast, identifier, with_for_update=True)
        if row and row.replay_job_id:
            return {"job_id": row.replay_job_id}
        if not row or not row.archive_until or row.archive_until <= now():
            raise missing()
        path = archive_path(identifier)
        if (
            path.is_symlink()
            or not path.is_file()
            or not 0 < path.stat().st_size <= MAX_REPLAY_BYTES
        ):
            raise missing()
        rights = provenance(
            body.rights_holder, body.license, body.attribution, body.origin
        )
        rights["replay_expires_at"] = row.archive_until.isoformat()
        uid = uuid4()
        destination = path_for(uid)
        with TemporaryDirectory(
            prefix=".replay-job-", dir=destination.parent
        ) as folder:
            specimen = Path(folder) / "replay.mp4"
            shutil.copyfile(path, specimen)
            with specimen.open("rb") as stream:
                checksum = hashlib.file_digest(stream, "sha256").hexdigest()
            admit_job(
                db,
                user,
                uid,
                body.playable_id,
                specimen,
                rights,
                "local",
                specimen.stat().st_size,
                checksum,
            )
            row.replay_job_id = uid
            audit(db, user, "approve_live_replay", identifier)
        return {"job_id": uid}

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
