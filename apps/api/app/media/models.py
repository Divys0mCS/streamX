"""Source provenance and credentials bound to an authenticated login."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from ..db.models import Base, Identified, Timestamped

KINDS = (
    "local_mp4",
    "local_hls",
    "remote_mp4",
    "remote_hls",
    "external_embed",
    "official_link",
)


class MediaSource(Identified, Timestamped, Base):
    __tablename__ = "media_sources"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('local_mp4','local_hls','remote_mp4','remote_hls','external_embed','official_link')",
            name="kind",
        ),
        CheckConstraint(
            "rights IN ('unverified','authorized','revoked')", name="rights"
        ),
        CheckConstraint(
            "verified_duration_ms IS NULL OR verified_duration_ms > 0",
            name="verified_duration",
        ),
        CheckConstraint("priority >= 0", name="priority"),
        CheckConstraint(
            "rights <> 'authorized' OR (verified_at IS NOT NULL AND rights_holder <> '' AND license_type <> '' AND origin <> '')",
            name="provenance",
        ),
        CheckConstraint(
            "(kind IN ('local_mp4','local_hls') AND asset_id IS NOT NULL AND external_ref IS NULL) OR (kind NOT IN ('local_mp4','local_hls') AND asset_id IS NULL AND external_ref IS NOT NULL)",
            name="reference_kind",
        ),
        ForeignKeyConstraint(
            ["asset_id", "playable_id"],
            ["media_assets.id", "media_assets.playable_id"],
            ondelete="RESTRICT",
        ),
        UniqueConstraint("playable_id", "fingerprint"),
    )
    playable_id: Mapped[UUID] = mapped_column(
        ForeignKey("playables.id", ondelete="RESTRICT")
    )
    asset_id: Mapped[UUID | None]
    kind: Mapped[str] = mapped_column(String(24))
    provider: Mapped[str] = mapped_column(String(48))
    external_ref: Mapped[str | None] = mapped_column(String(1024))
    fingerprint: Mapped[str] = mapped_column(String(64))
    verified_duration_ms: Mapped[int | None]
    priority: Mapped[int]
    enabled: Mapped[bool] = mapped_column(server_default=false())
    rights: Mapped[str] = mapped_column(String(16))
    rights_holder: Mapped[str] = mapped_column(String(180))
    origin: Mapped[str] = mapped_column(String(180))
    license_type: Mapped[str] = mapped_column(String(80))
    attribution: Mapped[str]
    territory: Mapped[str | None] = mapped_column(String(80))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rights_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PlaybackSession(Identified, Timestamped, Base):
    __tablename__ = "playback_sessions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["login_id", "user_id"],
            ["login_sessions.id", "login_sessions.user_id"],
            ondelete="CASCADE",
        ),
        CheckConstraint("expires_at > created_at", name="expiration"),
    )
    login_id: Mapped[UUID] = mapped_column(index=True)
    user_id: Mapped[UUID]
    source_id: Mapped[UUID] = mapped_column(
        ForeignKey("media_sources.id", ondelete="RESTRICT")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    rendition_set_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("rendition_sets.id", ondelete="RESTRICT")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
