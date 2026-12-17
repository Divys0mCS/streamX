from datetime import datetime
from uuid import UUID

from sqlalchemy import JSON, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from ..db.models import Base, Identified


class ImportedMetadata(Base):
    __tablename__ = "imported_metadata"
    kind: Mapped[str] = mapped_column(String(5), primary_key=True)
    provider_id: Mapped[int] = mapped_column(primary_key=True)
    title_id: Mapped[UUID] = mapped_column(
        ForeignKey("titles.id", ondelete="CASCADE"), unique=True
    )
    details: Mapped[dict[str, object]] = mapped_column(JSON)
    refreshed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class AdminChange(Identified, Base):
    __tablename__ = "admin_changes"
    actor_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    operation: Mapped[str] = mapped_column(String(24))
    target_id: Mapped[UUID]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
