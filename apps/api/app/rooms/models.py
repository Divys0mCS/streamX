from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, text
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
