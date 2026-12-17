"""Catalogue and media schema. Stable slugs identify reference values."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    MetaData,
    Numeric,
    String,
    Table,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class Reference:
    slug: Mapped[str] = mapped_column(String(48), primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True)


class Industry(Reference, Base):
    __tablename__ = "industries"


class Genre(Reference, Base):
    __tablename__ = "genres"


class Language(Reference, Base):
    __tablename__ = "languages"


class Country(Reference, Base):
    __tablename__ = "countries"


class Classification(Reference, Base):
    __tablename__ = "classifications"


class Identified:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)


class Timestamped:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Title(Identified, Timestamped, Base):
    __tablename__ = "titles"
    __table_args__ = (
        CheckConstraint("kind IN ('movie', 'series', 'tv')", name="kind"),
        CheckConstraint("release_year BETWEEN 1888 AND 2200", name="release_year"),
        CheckConstraint("duration_ms IS NULL OR duration_ms > 0", name="duration"),
        CheckConstraint("rating BETWEEN 0 AND 10", name="rating"),
        CheckConstraint("popularity >= 0", name="popularity"),
        UniqueConstraint("id", "kind"),
        Index("ix_titles_recent", "added_on", "id"),
    )
    slug: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(180))
    synopsis: Mapped[str]
    kind: Mapped[str] = mapped_column(String(8), index=True)
    industry: Mapped[str] = mapped_column(
        ForeignKey("industries.slug", ondelete="RESTRICT"), index=True
    )
    original_language: Mapped[str] = mapped_column(
        ForeignKey("languages.slug", ondelete="RESTRICT"), index=True
    )
    classification: Mapped[str] = mapped_column(
        ForeignKey("classifications.slug", ondelete="RESTRICT")
    )
    release_year: Mapped[int] = mapped_column(index=True)
    duration_ms: Mapped[int | None]
    poster: Mapped[str]
    backdrop: Mapped[str]
    rating: Mapped[Decimal] = mapped_column(Numeric(3, 1))
    popularity: Mapped[int]
    added_on: Mapped[date]
    published: Mapped[bool] = mapped_column(server_default=false())


def associate(name: str, reference: str, column: str) -> Table:
    return Table(
        name,
        Base.metadata,
        Column(
            "title_id", ForeignKey("titles.id", ondelete="CASCADE"), primary_key=True
        ),
        Column(
            column,
            ForeignKey(reference + ".slug", ondelete="RESTRICT"),
            primary_key=True,
        ),
    )


title_genres = associate("title_genres", "genres", "genre")
Index("ix_title_genres_genre_title", title_genres.c.genre, title_genres.c.title_id)
title_countries = associate("title_countries", "countries", "country")
declared_audio = associate("declared_audio_languages", "languages", "language")
declared_subtitles = associate("declared_subtitle_languages", "languages", "language")


class Season(Identified, Timestamped, Base):
    __tablename__ = "seasons"
    __table_args__ = (
        ForeignKeyConstraint(
            ["title_id", "title_kind"],
            ["titles.id", "titles.kind"],
            ondelete="RESTRICT",
        ),
        CheckConstraint("title_kind IN ('series', 'tv')", name="episodic"),
        CheckConstraint("number > 0", name="positive_number"),
        UniqueConstraint("title_id", "number"),
    )
    title_id: Mapped[UUID]
    title_kind: Mapped[str] = mapped_column(String(8))
    number: Mapped[int]
    name: Mapped[str] = mapped_column(String(180))


class Episode(Identified, Timestamped, Base):
    __tablename__ = "episodes"
    __table_args__ = (
        CheckConstraint("number > 0", name="positive_number"),
        UniqueConstraint("season_id", "number"),
        CheckConstraint("duration_ms IS NULL OR duration_ms > 0", name="duration"),
    )
    season_id: Mapped[UUID] = mapped_column(
        ForeignKey("seasons.id", ondelete="RESTRICT")
    )
    number: Mapped[int]
    name: Mapped[str] = mapped_column(String(180))

    synopsis: Mapped[str | None]
    duration_ms: Mapped[int | None]


class Playable(Identified, Timestamped, Base):
    __tablename__ = "playables"
    __table_args__ = (
        CheckConstraint(
            "(movie_id IS NOT NULL AND movie_kind IS NOT NULL AND movie_kind = 'movie' AND episode_id IS NULL) OR "
            "(movie_id IS NULL AND movie_kind IS NULL AND episode_id IS NOT NULL)",
            name="exclusive_owner",
        ),
        ForeignKeyConstraint(
            ["movie_id", "movie_kind"],
            ["titles.id", "titles.kind"],
            ondelete="RESTRICT",
        ),
    )
    movie_id: Mapped[UUID | None] = mapped_column(unique=True)
    movie_kind: Mapped[str | None] = mapped_column(String(8))
    episode_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("episodes.id", ondelete="RESTRICT"), unique=True
    )


class MediaAsset(Identified, Timestamped, Base):
    __tablename__ = "media_assets"
    __table_args__ = (
        CheckConstraint("version > 0", name="version"),
        CheckConstraint("duration_ms IS NULL OR duration_ms > 0", name="duration"),
        CheckConstraint(
            "status IN ('draft', 'processing', 'ready', 'failed', 'retired')",
            name="status",
        ),
        CheckConstraint(
            "status <> 'ready' OR (duration_ms IS NOT NULL AND storage_key IS NOT NULL)",
            name="ready_metadata",
        ),
        UniqueConstraint("playable_id", "version"),
        UniqueConstraint("id", "playable_id", name="uq_media_assets_id_playable"),
    )
    playable_id: Mapped[UUID] = mapped_column(
        ForeignKey("playables.id", ondelete="RESTRICT")
    )
    version: Mapped[int]
    status: Mapped[str] = mapped_column(String(12))
    duration_ms: Mapped[int | None]
    storage_key: Mapped[str | None]


class Track(Identified, Timestamped):
    asset_id: Mapped[UUID] = mapped_column(
        ForeignKey("media_assets.id", ondelete="CASCADE")
    )
    language: Mapped[str] = mapped_column(
        ForeignKey("languages.slug", ondelete="RESTRICT")
    )
    track_number: Mapped[int]
    storage_key: Mapped[str | None]


class AudioTrack(Track, Base):
    __tablename__ = "audio_tracks"
    __table_args__ = (
        UniqueConstraint("asset_id", "track_number"),
        CheckConstraint("track_number >= 0", name="number"),
        CheckConstraint("role IN ('original', 'dub', 'descriptive')", name="role"),
    )
    role: Mapped[str] = mapped_column(String(16))


class SubtitleTrack(Track, Base):
    __tablename__ = "subtitle_tracks"
    __table_args__ = (
        UniqueConstraint("asset_id", "track_number"),
        CheckConstraint("track_number >= 0", name="number"),
    )
    format: Mapped[str] = mapped_column(String(16))
