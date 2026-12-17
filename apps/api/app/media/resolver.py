"""Shared source eligibility for discovery and authorized delivery."""

from uuid import UUID

from sqlalchemy import ColumnElement, String, and_, cast, false, func, or_, select, true
from sqlalchemy.orm.util import AliasedClass
from sqlalchemy.orm import Session, aliased

from ..db.models import Episode, MediaAsset, Playable, Season, Title
from .models import MediaSource
from .providers import DEMO_HLS_REF, DEMO_REF, official_destination, remote_enabled


def eligible() -> ColumnElement[bool]:
    local = and_(
        MediaSource.kind.in_(("local_mp4", "local_hls")),
        or_(
            MediaSource.provider == "local",
            and_(MediaSource.kind == "local_mp4", MediaSource.provider == "s3-private"),
        ),
        MediaAsset.status == "ready",
        MediaAsset.storage_key.op("~")(r"^[a-f0-9]{64}\.mp4$"),
    )
    remote = and_(
        MediaSource.provider == "synthetic-loopback",
        true() if remote_enabled() else false(),
        or_(
            and_(
                MediaSource.kind == "remote_mp4", MediaSource.external_ref == DEMO_REF
            ),
            and_(
                MediaSource.kind == "remote_hls",
                MediaSource.external_ref == DEMO_HLS_REF,
            ),
        ),
    )
    parent = aliased(MediaSource)
    derived = (
        select(parent.id)
        .where(
            parent.playable_id == MediaSource.playable_id,
            func.replace(cast(parent.id, String), "-", "")
            == func.left(MediaSource.fingerprint, 32),
            authorized_source(parent),
            or_(
                and_(
                    MediaSource.kind == "local_hls",
                    parent.kind == "local_mp4",
                    parent.provider == "local",
                    parent.asset_id == MediaSource.asset_id,
                ),
                and_(
                    MediaSource.kind == "remote_hls",
                    parent.kind == "remote_mp4",
                    parent.provider == "synthetic-loopback",
                    parent.external_ref == DEMO_REF,
                ),
            ),
        )
        .correlate(MediaSource)
        .exists()
    )
    return and_(
        authorized_source(),
        or_(local, remote),
        or_(MediaSource.kind.in_(("local_mp4", "remote_mp4")), derived),
    )


def authorized_source(
    source: type[MediaSource] | AliasedClass[MediaSource] = MediaSource,
) -> ColumnElement[bool]:
    return and_(
        source.enabled.is_(True),
        source.rights == "authorized",
        source.verified_at <= func.statement_timestamp(),
        source.territory.is_(None),
        or_(
            source.rights_expires_at.is_(None),
            source.rights_expires_at > func.statement_timestamp(),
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
