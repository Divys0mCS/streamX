"""Room-scoped chat persistence, visibility, and moderation."""

import os
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from ..db.session import engine_for

from ..auth.models import User
from ..auth.routes import now
from ..auth.security import AuthError
from .models import Membership, Message, Preference, Report, Room
from .protocol import ChatMessage, ChatPage, ChatPreference

PAGE_SIZE = 25
HISTORY_CAP = 300


def cutoff_seconds() -> int:
    return max(
        60, min(28800, int(os.getenv("STREAMX_ROOM_CHAT_RETENTION_SECONDS", "28800")))
    )


def cutoff() -> datetime:
    return now() - timedelta(seconds=cutoff_seconds())


def host_only(room: Room, user: UUID) -> None:
    if room.host_id != user:
        raise AuthError(403, "ROOM_ROLE", "Only the room host can do that.")


def hidden(db: Session, room_id: UUID, viewer: UUID) -> set[UUID]:
    rules = db.scalars(
        select(Preference).where(
            Preference.room_id == room_id,
            or_(
                Preference.viewer_id == viewer,
                (Preference.target_id == viewer) & Preference.blocked,
            ),
        )
    )
    return {
        rule.target_id if rule.viewer_id == viewer else rule.viewer_id for rule in rules
    }


def history(
    db: Session, room: Room, viewer: UUID, before: int | None, review: bool
) -> ChatPage:
    if review:
        host_only(room, viewer)
    report_count = (
        select(func.count())
        .select_from(Report)
        .where(Report.message_id == Message.id)
        .correlate(Message)
        .scalar_subquery()
    )
    query = (
        select(Message, User.display_name, report_count)
        .join(User, User.id == Message.author_id)
        .where(
            Message.room_id == room.id,
            Message.sent_at >= cutoff(),
        )
    )
    if review:
        query = query.where(report_count > 0)
    else:
        query = query.where(Message.author_id.not_in(hidden(db, room.id, viewer)))
    if before is not None:
        query = query.where(Message.id < before)
    rows = db.execute(query.order_by(Message.id.desc()).limit(PAGE_SIZE + 1)).all()
    return ChatPage(
        items=[
            ChatMessage(
                id=m.id,
                author_id=m.author_id,
                author=name,
                text=m.body,
                sent_at=m.sent_at,
                reports=count if room.host_id == viewer else 0,
            )
            for m, name, count in rows[:PAGE_SIZE]
        ],
        before=rows[PAGE_SIZE - 1][0].id if len(rows) > PAGE_SIZE else None,
    )


def send(db: Session, room: Room, member: Membership, body: str) -> None:
    db.add(Message(room_id=room.id, author_id=member.user_id, body=body))
    db.flush()
    overflow = (
        select(Message.id)
        .where(Message.room_id == room.id)
        .order_by(Message.id.desc())
        .offset(HISTORY_CAP)
        .limit(1)
        .scalar_subquery()
    )
    db.execute(
        delete(Message).where(
            Message.room_id == room.id,
            or_(Message.sent_at < cutoff(), Message.id <= overflow),
        )
    )
    room.chat_revision += 1


def message_for(db: Session, room: Room, message_id: int) -> Message:
    message = db.get(Message, message_id)
    if message is None or message.room_id != room.id or message.sent_at < cutoff():
        raise AuthError(404, "MESSAGE_UNAVAILABLE", "Message unavailable.")
    return message


def preference(
    db: Session, room: Room, viewer: UUID, target: UUID, options: ChatPreference
) -> None:
    member = db.get(Membership, (room.id, target))
    if viewer == target or not member or member.removed_at is not None:
        raise AuthError(404, "MEMBER_UNAVAILABLE", "Participant unavailable.")
    entry = db.get(Preference, (room.id, viewer, target))
    if options.muted or options.blocked:
        if (
            entry is None
            and (
                db.scalar(
                    select(func.count())
                    .select_from(Preference)
                    .where(
                        Preference.room_id == room.id, Preference.viewer_id == viewer
                    )
                )
                or 0
            )
            >= 48
        ):
            raise AuthError(
                409,
                "CHAT_PREFERENCE_LIMIT",
                "The room chat preference limit was reached.",
            )
        db.merge(
            Preference(
                room_id=room.id,
                viewer_id=viewer,
                target_id=target,
                muted=options.muted,
                blocked=options.blocked,
            )
        )
    elif entry is not None:
        db.delete(entry)
    room.chat_revision += 1


def purge_expired(db: Session) -> int:
    expired = (
        select(Message.id)
        .where(Message.sent_at < cutoff())
        .order_by(Message.sent_at)
        .limit(500)
        .with_for_update(skip_locked=True)
    )
    return len(
        db.scalars(
            delete(Message).where(Message.id.in_(expired)).returning(Message.id)
        ).all()
    )


if __name__ == "__main__":
    engine = engine_for(os.environ["STREAMX_DATABASE_URL"])
    try:
        with Session(engine) as session, session.begin():
            print(f"Purged {purge_expired(session)} expired room chat messages.")
    finally:
        engine.dispose()
