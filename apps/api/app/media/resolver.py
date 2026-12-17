"""Shared source eligibility for discovery and authorized delivery."""

from uuid import UUID

from sqlalchemy import ColumnElement, and_, false, func, or_, select
from sqlalchemy.orm import Session, aliased

from ..db.models import Episode, MediaAsset, Playable, Season, Title
from .models import MediaSource
from .providers import DEMO_REF, official_destination, remote_enabled


def eligible() -> ColumnElement[bool]:
    local = and_(
        MediaSource.kind == "local_mp4",
        MediaSource.provider == "local",
        MediaAsset.status == "ready",
        MediaAsset.storage_key.op("~")(r"^[a-f0-9]{64}\.mp4$"),
    )
    remote = and_(
        MediaSource.kind == "remote_mp4",
        MediaSource.provider == "synthetic-loopback",
        MediaSource.external_ref == DEMO_REF,
        MediaSource.external_ref.is_not(None) if remote_enabled() else false(),
    )
    return and_(authorized_source(), or_(local, remote))


def authorized_source() -> ColumnElement[bool]:
    return and_(
        MediaSource.enabled.is_(True),
        MediaSource.rights == "authorized",
        MediaSource.verified_at <= func.now(),
        MediaSource.territory.is_(None),
        or_(
            MediaSource.rights_expires_at.is_(None),
            MediaSource.rights_expires_at > func.now(),
        ),
    )


def available_playable(owner: ColumnElement[bool]) -> ColumnElement[UUID]:
    return (
        select(Playable.id)
        .join(MediaSource, MediaSource.playable_id == Playable.id)
        .outerjoin(MediaAsset, MediaAsset.id == MediaSource.asset_id)
        .where(owner, eligible())
        .limit(1)
        .scalar_subquery()
    )


def find(
    db: Session, playable: UUID | None = None, source: UUID | None = None
) -> list[tuple[MediaSource, str | None]]:
    movie, series = aliased(Title), aliased(Title)
    stmt = (
        select(MediaSource, MediaAsset.storage_key)
        .join(Playable, Playable.id == MediaSource.playable_id)
        .outerjoin(MediaAsset, MediaAsset.id == MediaSource.asset_id)
        .outerjoin(movie, movie.id == Playable.movie_id)
        .outerjoin(Episode, Episode.id == Playable.episode_id)
        .outerjoin(Season, Season.id == Episode.season_id)
        .outerjoin(series, series.id == Season.title_id)
        .where(eligible(), or_(movie.published.is_(True), series.published.is_(True)))
    )
    if playable:
        stmt = stmt.where(Playable.id == playable)
    if source:
        stmt = stmt.where(MediaSource.id == source)
    return [
        (row[0], row[1])
        for row in db.execute(
            stmt.order_by(MediaSource.priority, MediaSource.id).limit(8)
        )
    ]


def official_for_title(db: Session, title_id: UUID) -> str | None:
    rows = db.scalars(
        select(MediaSource.external_ref)
        .join(Playable, Playable.id == MediaSource.playable_id)
        .where(
            Playable.movie_id == title_id,
            MediaSource.kind == "official_link",
            MediaSource.provider == "official-https",
            authorized_source(),
        )
        .order_by(MediaSource.priority, MediaSource.id)
        .limit(8)
    )
    return next(
        (approved for value in rows if (approved := official_destination(value))), None
    )
