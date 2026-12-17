"""PostgreSQL identity, role and opaque session persistence."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..db.models import Base, Identified, Timestamped


class Role(Base):
    __tablename__ = "roles"
    slug: Mapped[str] = mapped_column(String(16), primary_key=True)
    __table_args__ = (CheckConstraint("slug IN ('user', 'admin')", name="valid_slug"),)


class User(Identified, Timestamped, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'disabled')", name="status"),
        CheckConstraint("email = lower(btrim(email))", name="canonical_email"),
        CheckConstraint(
            "char_length(btrim(display_name)) BETWEEN 1 AND 80", name="display_name"
        ),
    )
    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(80))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(ForeignKey("roles.slug", ondelete="RESTRICT"))
    status: Mapped[str] = mapped_column(String(16), server_default="active")
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LoginSession(Identified, Timestamped, Base):
    __tablename__ = "login_sessions"
    __table_args__ = (
        CheckConstraint("octet_length(token_digest) = 32", name="digest_length"),
        CheckConstraint("expires_at > created_at", name="expiration"),
        CheckConstraint("last_active_at >= created_at", name="activity"),
        CheckConstraint(
            "revoked_at IS NULL OR revoked_at >= created_at", name="revocation"
        ),
        UniqueConstraint("id", "user_id", name="uq_login_sessions_id_user"),
        Index("ix_login_sessions_cleanup", "last_active_at", "id"),
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token_digest: Mapped[bytes] = mapped_column(unique=True)
    last_active_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
