"""PostgreSQL is the durable authority for dispatch and execution state."""

from datetime import datetime
from uuid import UUID
from typing import Any

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column

from ..db.models import Base, Identified, Timestamped


class MediaJob(Identified, Timestamped, Base):
    __tablename__ = "media_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','running','succeeded','dead','cancelled')",
            name="status",
        ),
        CheckConstraint(
            "attempts BETWEEN 0 AND 3 AND progress BETWEEN 0 AND 100", name="limits"
        ),
        CheckConstraint(
            "backend IN ('local','s3') AND size BETWEEN 1 AND 134217728",
            name="specimen",
        ),
        CheckConstraint(
            "(status = 'running' AND lease_token IS NOT NULL AND lease_until IS NOT NULL) OR "
            "(status <> 'running' AND lease_token IS NULL AND lease_until IS NULL)",
            name="lease",
        ),
        Index("ix_media_jobs_dispatch", "status", "available_at", "notified_at"),
        Index("ix_media_jobs_lease", "status", "lease_until"),
    )

    actor_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    playable_id: Mapped[UUID] = mapped_column(
        ForeignKey("playables.id", ondelete="RESTRICT")
    )
    source_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("media_sources.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(12), default="queued")
    backend: Mapped[str] = mapped_column(String(5))
    rights: Mapped[dict[str, str]] = mapped_column(JSON)
    rendition_heights: Mapped[list[int] | None] = mapped_column(JSON)
    sha256: Mapped[str] = mapped_column(String(64))
    size: Mapped[int]
    attempts: Mapped[int] = mapped_column(default=0)
    progress: Mapped[int] = mapped_column(default=0)
    error: Mapped[str | None] = mapped_column(String(120))
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[UUID | None]
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RenditionSet(Base):
    __tablename__ = "rendition_sets"
    __table_args__ = (
        CheckConstraint("status IN ('pending','ready')", name="status"),
        CheckConstraint("backend IN ('local','s3')", name="backend"),
        Index("ix_rendition_sets_cleanup", "status", "cleanup_at"),
        Index(
            "uq_rendition_sets_ready_job",
            "job_id",
            unique=True,
            postgresql_where=text("status = 'ready'"),
        ),
    )

    # The owning attempt's lease token is also the private storage namespace.
    id: Mapped[UUID] = mapped_column(primary_key=True)
    job_id: Mapped[UUID] = mapped_column(
        ForeignKey("media_jobs.id", ondelete="RESTRICT")
    )
    backend: Mapped[str] = mapped_column(String(5))
    status: Mapped[str] = mapped_column(String(8))
    manifest: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    cleanup_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
