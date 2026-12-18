from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Text,
    String,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..db.models import Base, Identified, Timestamped


class Room(Identified, Timestamped, Base):
    __tablename__ = "watch_rooms"
    __table_args__ = (
        CheckConstraint(
            "playback_sequence >= 0 AND playback_position_ms >= 0",
            name="playback_bounds",
        ),
    )

    playback_sequence: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    playback_position_ms: Mapped[int] = mapped_column(
        BigInteger, server_default=text("0")
    )
    playback_playing: Mapped[bool] = mapped_column(server_default=text("false"))
    playback_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )

    host_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    playable_id: Mapped[UUID] = mapped_column(
        ForeignKey("playables.id", ondelete="CASCADE")
    )
    invitation_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True)
    )
    chat_revision: Mapped[int] = mapped_column(BigInteger, server_default=text("0"))
    invitation_digest: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Membership(Base):
    __tablename__ = "watch_room_members"

    room_id: Mapped[UUID] = mapped_column(
        ForeignKey("watch_rooms.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )

    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    access_id: Mapped[UUID] = mapped_column(server_default=text("gen_random_uuid()"))


class Message(Base):
    __tablename__ = "watch_room_messages"
    __table_args__ = (Index("ix_watch_room_messages_room_page", "room_id", "id"),)
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    room_id: Mapped[UUID] = mapped_column(
        ForeignKey("watch_rooms.id", ondelete="CASCADE")
    )
    author_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    body: Mapped[str] = mapped_column(Text)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("clock_timestamp()"), index=True
    )


class Preference(Base):
    __tablename__ = "watch_room_chat_preferences"
    __table_args__ = (
        CheckConstraint(
            "viewer_id <> target_id AND (muted OR blocked)", name="preference"
        ),
    )
    room_id: Mapped[UUID] = mapped_column(
        ForeignKey("watch_rooms.id", ondelete="CASCADE"), primary_key=True
    )
    viewer_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    target_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    muted: Mapped[bool]
    blocked: Mapped[bool]


class Report(Base):
    __tablename__ = "watch_room_message_reports"
    message_id: Mapped[int] = mapped_column(
        ForeignKey("watch_room_messages.id", ondelete="CASCADE"), primary_key=True
    )
    reporter_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    reason: Mapped[str] = mapped_column(String(12))
