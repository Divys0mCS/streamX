"""Persistent live channel and broadcast authorization."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from ..db.models import Base, Identified, Timestamped


class Channel(Identified, Timestamped, Base):
    __tablename__ = "live_channels"

    slug: Mapped[str] = mapped_column(String(48), unique=True)
    name: Mapped[str] = mapped_column(String(100))
    published: Mapped[bool] = mapped_column(default=False)


class Broadcast(Identified, Timestamped, Base):
    __tablename__ = "live_broadcasts"
    __table_args__ = (
        CheckConstraint(
            "status IN ('scheduled', 'live', 'offline', 'failed')", name="status"
        ),
        CheckConstraint("slot = 1", name="single_slot"),
        Index(
            "uq_live_broadcasts_active_slot",
            "slot",
            unique=True,
            postgresql_where=text("status IN ('scheduled', 'live')"),
        ),
    )

    channel_id: Mapped[UUID] = mapped_column(
        ForeignKey("live_channels.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(9), default="scheduled")
    slot: Mapped[int] = mapped_column(default=1)
    credential_digest: Mapped[str | None] = mapped_column(String(64))
    rights_note: Mapped[str] = mapped_column(String(300))
    publish_before: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    archive_requested: Mapped[bool] = mapped_column(server_default=text("false"))
    archive_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    replay_job_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("media_jobs.id", ondelete="SET NULL")
    )
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Program(Identified, Timestamped, Base):
    __tablename__ = "live_programs"
    __table_args__ = (
        CheckConstraint("starts_at < ends_at", name="ordered_interval"),
        Index("ix_live_programs_channel_start", "channel_id", "starts_at"),
    )
    channel_id: Mapped[UUID] = mapped_column(
        ForeignKey("live_channels.id", ondelete="CASCADE")
    )
    name: Mapped[str] = mapped_column(String(120))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
