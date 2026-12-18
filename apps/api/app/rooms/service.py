from datetime import timedelta
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth.models import User
from ..auth.routes import now, resolve, unauthorized
from ..auth.security import AuthError
from ..db.models import MediaAsset
from ..media.resolver import find
from .models import Membership, Preference, Room
from .protocol import (
    Command,
    Created,
    Participant,
    PlaybackResult,
    PlaybackState,
    Invite,
    RoomView,
    Snapshot,
)

ROOM_SIZE = 12
USER_ROOMS = 24


def available() -> AuthError:
    return AuthError(404, "ROOM_UNAVAILABLE", "Room unavailable.")


def open_room(room: Room | None) -> bool:
    return room is not None and room.closed_at is None and room.expires_at > now()


def view(room: Room, user: UUID) -> RoomView:
    return RoomView(
        id=room.id,
        playable_id=room.playable_id,
        role="host" if room.host_id == user else "participant",
        expires_at=room.expires_at,
    )


def invite_digest(code: str) -> str:
    return sha256(code.encode("ascii")).hexdigest()


def mine(db: Session, user: UUID) -> list[RoomView]:
    rooms = db.scalars(
        select(Room)
        .join(Membership)
        .where(
            Membership.user_id == user,
            Membership.removed_at.is_(None),
            Room.closed_at.is_(None),
            Room.expires_at > now(),
        )
        .order_by(Room.created_at.desc())
        .limit(USER_ROOMS)
    )
    return [view(room, user) for room in rooms]


def member_capacity(db: Session, user: UUID) -> None:
    if len(mine(db, user)) >= USER_ROOMS:
        raise AuthError(409, "ROOM_LIMIT", "Leave a room before joining another.")


def create(db: Session, user: UUID, playable: UUID) -> Created:
    if not find(db, playable=playable):
        raise available()
    member_capacity(db, user)
    count = db.scalar(
        select(func.count())
        .select_from(Room)
        .where(
            Room.host_id == user,
            Room.closed_at.is_(None),
            Room.expires_at > now(),
        )
    )
    if count is not None and count >= 5:
        raise AuthError(409, "ROOM_LIMIT", "Close a room before creating another.")
    room = Room(
        host_id=user,
        playable_id=playable,
        expires_at=now() + timedelta(hours=8),
    )
    invitation = issue(room)
    db.add(room)
    db.flush()
    db.add(Membership(room_id=room.id, user_id=user))
    return Created(**invitation.model_dump(), **view(room, user).model_dump())


def join(db: Session, user: UUID, code: str) -> RoomView:
    room = db.scalar(
        select(Room)
        .where(Room.invitation_digest == invite_digest(code))
        .with_for_update()
    )
    if room is None or not open_room(room) or not find(db, playable=room.playable_id):
        raise available()
    if room.invitation_expires_at is None or room.invitation_expires_at <= now():
        raise available()
    member = db.get(Membership, (room.id, user))
    if member is not None and member.removed_at is not None:
        raise available()
    if member is None:
        if (
            db.scalar(
                select(func.count())
                .select_from(Membership)
                .where(Membership.room_id == room.id)
            )
            or 0
        ) >= 48:
            raise AuthError(
                409,
                "ROOM_FULL",
                "The host must clear a removed participant before accepting new members.",
            )
        member_capacity(db, user)
        count = db.scalar(
            select(func.count())
            .select_from(Membership)
            .where(Membership.room_id == room.id, Membership.removed_at.is_(None))
        )
        if count is not None and count >= ROOM_SIZE:
            raise AuthError(409, "ROOM_FULL", "This room is full.")
        db.add(Membership(room_id=room.id, user_id=user))
    return view(room, user)


def exit_room(db: Session, user: UUID, room_id: UUID, close: bool) -> None:
    room = db.get(Room, room_id, with_for_update=True)
    member = db.get(Membership, (room_id, user))
    if room is None or member is None or member.removed_at is not None:
        raise available()
    if close != (room.host_id == user):
        raise AuthError(
            403, "ROOM_ROLE", "Hosts can close rooms. Participants can leave rooms."
        )
    if close and room.closed_at is None:
        room.closed_at = now()
    elif not close:
        db.delete(member)


def membership(
    db: Session,
    token: str,
    room_id: UUID,
    *,
    lock: bool = False,
    access: UUID | None = None,
) -> tuple[Room, Membership]:
    identity = resolve(db, token, lock=lock)
    if identity is None:
        raise unauthorized()
    user = identity[1].id
    room = db.get(Room, room_id, with_for_update=lock)
    member = db.get(Membership, (room_id, user))
    if (
        room is None
        or not open_room(room)
        or member is None
        or member.removed_at is not None
        or (access is not None and access != member.access_id)
        or not find(db, playable=room.playable_id)
    ):
        raise available()
    return room, member


def playback(room: Room) -> PlaybackState:
    return PlaybackState(
        sequence=room.playback_sequence,
        position_ms=room.playback_position_ms,
        playing=room.playback_playing,
        anchored_at_ms=int(room.playback_at.timestamp() * 1000),
    )


def command(
    db: Session, token: str, room_id: UUID, body: Command, access: UUID | None = None
) -> PlaybackResult:
    room, member = membership(db, token, room_id, lock=True, access=access)
    if member.user_id != room.host_id:
        return PlaybackResult(
            accepted=False, reason="forbidden", playback=playback(room)
        )
    if body.base_sequence != room.playback_sequence:
        return PlaybackResult(accepted=False, reason="stale", playback=playback(room))
    durations = []
    for source, _ in find(db, playable=room.playable_id):
        asset = db.get(MediaAsset, source.asset_id) if source.asset_id else None
        duration = asset.duration_ms if asset else source.verified_duration_ms
        if duration:
            durations.append(duration)
    duration = min(durations, default=0)
    if not duration or (body.position_ms is not None and body.position_ms >= duration):
        return PlaybackResult(
            accepted=False, reason="out_of_range", playback=playback(room)
        )
    stamp = db.execute(select(func.clock_timestamp())).scalar_one()
    position = room.playback_position_ms
    if room.playback_playing:
        position += max(0, int((stamp - room.playback_at).total_seconds() * 1000))
    if body.position_ms is not None:
        position = body.position_ms
    if body.action == "play" and position >= duration:
        position = 0
    room.playback_position_ms = min(position, duration)
    room.playback_playing = body.action == "play" or (
        body.action == "seek" and room.playback_playing
    )
    room.playback_at = stamp
    room.playback_sequence += 1
    return PlaybackResult(accepted=True, playback=playback(room))


def snapshot(
    db: Session, token: str, room_id: UUID, access: UUID | None = None
) -> Snapshot:
    room, member = membership(db, token, room_id, access=access)
    members = db.execute(
        select(User.id, User.display_name, Membership.removed_at)
        .join(Membership)
        .where(
            Membership.room_id == room_id,
            User.status == "active",
            (Membership.removed_at.is_(None) | (room.host_id == member.user_id)),
        )
        .order_by(Membership.removed_at.asc().nulls_first(), User.id)
        .limit(ROOM_SIZE + 36)
    )
    preferences = {
        rule.target_id: rule
        for rule in db.scalars(
            select(Preference).where(
                Preference.room_id == room_id, Preference.viewer_id == member.user_id
            )
        )
    }
    return Snapshot(
        room=view(room, member.user_id),
        chat_revision=room.chat_revision,
        playback=playback(room),
        participants=[
            Participant(
                id=member,
                display_name=name,
                removed=removed is not None,
                muted=member in preferences and preferences[member].muted,
                blocked=member in preferences and preferences[member].blocked,
                role="host" if member == room.host_id else "participant",
            )
            for member, name, removed in members
        ],
    )


def issue(room: Room) -> Invite:
    code = token_urlsafe(32)
    expiry = min(room.expires_at, now() + timedelta(minutes=30))
    room.invitation_digest = invite_digest(code)
    room.invitation_expires_at = expiry
    return Invite(invitation=code, invitation_expires_at=expiry)
