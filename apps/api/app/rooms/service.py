from datetime import timedelta
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..auth.models import User
from ..auth.routes import now, resolve, unauthorized
from ..auth.security import AuthError
from ..media.resolver import find
from .models import Membership, Room
from .protocol import Created, Participant, RoomView, Snapshot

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
    code = token_urlsafe(32)
    room = Room(
        host_id=user,
        playable_id=playable,
        invitation_digest=invite_digest(code),
        expires_at=now() + timedelta(hours=8),
    )
    db.add(room)
    db.flush()
    db.add(Membership(room_id=room.id, user_id=user))
    return Created(invitation=code, **view(room, user).model_dump())


def join(db: Session, user: UUID, code: str) -> RoomView:
    room = db.scalar(
        select(Room)
        .where(Room.invitation_digest == invite_digest(code))
        .with_for_update()
    )
    if room is None or not open_room(room) or not find(db, playable=room.playable_id):
        raise available()
    if db.get(Membership, (room.id, user)) is None:
        member_capacity(db, user)
        count = db.scalar(
            select(func.count())
            .select_from(Membership)
            .where(Membership.room_id == room.id)
        )
        if count is not None and count >= ROOM_SIZE:
            raise AuthError(409, "ROOM_FULL", "This room is full.")
        db.add(Membership(room_id=room.id, user_id=user))
    return view(room, user)


def exit_room(db: Session, user: UUID, room_id: UUID, close: bool) -> None:
    room = db.get(Room, room_id, with_for_update=True)
    member = db.get(Membership, (room_id, user))
    if room is None or member is None:
        raise available()
    if close != (room.host_id == user):
        raise AuthError(
            403, "ROOM_ROLE", "Hosts can close rooms. Participants can leave rooms."
        )
    if close and room.closed_at is None:
        room.closed_at = now()
    elif not close:
        db.delete(member)


def snapshot(db: Session, token: str, room_id: UUID) -> Snapshot:
    identity = resolve(db, token)
    if identity is None:
        raise unauthorized()
    user = identity[1].id
    room = db.get(Room, room_id)
    if (
        room is None
        or not open_room(room)
        or db.get(Membership, (room_id, user)) is None
        or not find(db, playable=room.playable_id)
    ):
        raise available()
    members = db.execute(
        select(User.id, User.display_name)
        .join(Membership)
        .where(
            Membership.room_id == room_id,
            User.status == "active",
        )
        .order_by(User.id)
        .limit(ROOM_SIZE)
    )
    return Snapshot(
        room=view(room, user),
        participants=[
            Participant(
                id=member,
                display_name=name,
                role="host" if member == room.host_id else "participant",
            )
            for member, name in members
        ],
    )
