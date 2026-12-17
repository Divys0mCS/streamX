"""Private watchlist and viewing history with revision-checked progress."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    and_,
    delete,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Mapped, Session, mapped_column
from sqlalchemy.sql import func

from .auth.models import User
from .auth.routes import active, now, resolve, unauthorized
from .auth.security import AuthError, Cookies, csrf_for
from .db.models import Base, Episode, Playable, Season, Title
from .db.session import request_session
from .media.resolver import available_playable

Db = Annotated[Session, Depends(request_session)]
Page = Annotated[int, Query(ge=1, le=100)]
Size = Annotated[int, Query(ge=1, le=50)]


class WatchlistItem(Base):
    __tablename__ = "watchlist_items"
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    title_id: Mapped[UUID] = mapped_column(
        ForeignKey("titles.id", ondelete="CASCADE"), primary_key=True
    )
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    __table_args__ = (Index("ix_watchlist_recent", "user_id", "added_at", "title_id"),)


class ViewingProgress(Base):
    __tablename__ = "viewing_progress"
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    playable_id: Mapped[UUID] = mapped_column(
        ForeignKey("playables.id", ondelete="CASCADE"), primary_key=True
    )
    revision: Mapped[UUID]
    position_ms: Mapped[int | None]
    duration_ms: Mapped[int | None]
    completed: Mapped[bool]
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint(
            "(position_ms IS NULL AND duration_ms IS NULL AND updated_at IS NULL AND NOT completed) "
            "OR (position_ms IS NOT NULL AND duration_ms IS NOT NULL AND updated_at IS NOT NULL "
            "AND duration_ms > 0 AND position_ms BETWEEN 0 AND duration_ms)",
            name="valid_progress",
        ),
        Index("ix_viewing_progress_recent", "user_id", "updated_at", "playable_id"),
    )


class SaveProgress(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: UUID | None
    write_id: UUID
    position_ms: int = Field(ge=0, le=3_600_000, strict=True)
    completed: bool = Field(default=False, strict=True)


class Progress(BaseModel):
    revision: UUID | None
    position_ms: int
    duration_ms: int
    completed: bool
    next_playable_id: UUID | None = None


def next_episode(db: Session, playable_id: UUID) -> UUID | None:
    current = db.execute(
        select(Season.title_id, Season.number, Episode.number)
        .join(Episode, Episode.season_id == Season.id)
        .join(Playable, Playable.episode_id == Episode.id)
        .where(Playable.id == playable_id)
    ).one_or_none()
    if not current:
        return None
    title, season, episode = current
    available = available_playable(Playable.episode_id == Episode.id)
    return db.scalar(
        select(available)
        .select_from(Episode)
        .join(Season, Episode.season_id == Season.id)
        .where(
            Season.title_id == title,
            or_(
                Season.number > season,
                and_(Season.number == season, Episode.number > episode),
            ),
            available.is_not(None),
        )
        .order_by(Season.number, Episode.number)
        .limit(1)
    )


def progress(
    db: Session,
    user_id: UUID,
    playable: UUID,
    duration: int,
    body: SaveProgress | None = None,
) -> Progress:
    # Playback write authorization already locks the user before this read.
    row = db.get(ViewingProgress, (user_id, playable))
    revision = row.revision if row else None
    if body is not None and (row is None or row.revision != body.write_id):
        if body.revision != revision or body.write_id == body.revision:
            raise AuthError(
                409,
                "STALE_PROGRESS",
                "Viewing history changed. Reopen playback to update progress.",
            )
        if body.position_ms > duration or (
            body.completed and body.position_ms < duration * 0.95
        ):
            raise AuthError(
                422,
                "INVALID_PROGRESS",
                "Position is outside the verified playback interval.",
            )
        if row is None:
            row = ViewingProgress(user_id=user_id, playable_id=playable)
            db.add(row)
        row.revision = body.write_id
        row.position_ms = duration if body.completed else body.position_ms
        row.duration_ms = duration
        row.completed = body.completed
        row.updated_at = now()
        revision = row.revision
    return Progress(
        revision=revision,
        position_ms=min(row.position_ms or 0, duration) if row else 0,
        duration_ms=duration,
        completed=row.completed if row else False,
        next_playable_id=next_episode(db, playable) if body is None else None,
    )


class SavedTitle(BaseModel):
    id: UUID
    name: str
    slug: str
    content_type: str


class HistoryItem(SavedTitle):
    playable_id: UUID
    position_ms: int
    duration_ms: int
    completed: bool
    season: int | None
    episode: int | None


class WatchlistPage(BaseModel):
    items: list[SavedTitle]
    has_next: bool


class HistoryPage(BaseModel):
    items: list[HistoryItem]
    has_next: bool


def saved(title: Title) -> SavedTitle:
    return SavedTitle(
        id=title.id, name=title.name, slug=title.slug, content_type=title.kind
    )


def router_for(origins: list[str]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/library", tags=["Library"])
    cookies = Cookies(origins)

    def owner(request: Request, db: Session, write: bool = False) -> User:
        raw = cookies.cookie(request, cookies.session)
        if raw is None:
            raise unauthorized()
        if write:
            cookies.validate(request, csrf_for(raw))
        context = resolve(db, raw, lock=write)
        if context is None:
            raise unauthorized()
        login, user = context
        if write:
            db.refresh(login)
            if not active(login, user, now()):
                raise unauthorized()
        return user

    @router.get("/watchlist")
    def watchlist(
        request: Request, db: Db, page: Page = 1, size: Size = 20
    ) -> WatchlistPage:
        user = owner(request, db)
        rows = list(
            db.scalars(
                select(Title)
                .join(WatchlistItem, WatchlistItem.title_id == Title.id)
                .where(WatchlistItem.user_id == user.id, Title.published.is_(True))
                .order_by(WatchlistItem.added_at.desc(), Title.id)
                .offset((page - 1) * size)
                .limit(size + 1)
            )
        )
        return WatchlistPage(
            items=[saved(title) for title in rows[:size]], has_next=len(rows) > size
        )

    @router.get("/watchlist/{title_id}")
    def contains(title_id: UUID, request: Request, db: Db) -> dict[str, bool]:
        user = owner(request, db)
        row = db.scalar(
            select(WatchlistItem.title_id)
            .join(Title, Title.id == WatchlistItem.title_id)
            .where(
                WatchlistItem.title_id == title_id,
                WatchlistItem.user_id == user.id,
                Title.published.is_(True),
            )
        )
        return {"saved": row is not None}

    @router.put("/watchlist/{title_id}", status_code=204)
    def add(title_id: UUID, request: Request, db: Db) -> Response:
        user = owner(request, db, True)
        if (
            db.scalar(
                select(Title.id).where(Title.id == title_id, Title.published.is_(True))
            )
            is None
        ):
            raise AuthError(404, "TITLE_UNAVAILABLE", "Title unavailable.")
        db.execute(
            insert(WatchlistItem)
            .values(user_id=user.id, title_id=title_id)
            .on_conflict_do_nothing()
        )
        db.commit()
        return Response(status_code=204)

    @router.delete("/watchlist/{title_id}", status_code=204)
    def remove(title_id: UUID, request: Request, db: Db) -> Response:
        user = owner(request, db, True)
        db.execute(
            delete(WatchlistItem).where(
                WatchlistItem.user_id == user.id, WatchlistItem.title_id == title_id
            )
        )
        db.commit()
        return Response(status_code=204)

    @router.get("/history")
    def history(
        request: Request,
        db: Db,
        page: Page = 1,
        size: Size = 20,
        mode: Literal["all", "continue"] = "all",
    ) -> HistoryPage:
        user = owner(request, db)
        query = (
            select(ViewingProgress, Title, Season.number, Episode.number)
            .join(Playable, Playable.id == ViewingProgress.playable_id)
            .outerjoin(Episode, Episode.id == Playable.episode_id)
            .outerjoin(Season, Season.id == Episode.season_id)
            .join(
                Title, or_(Title.id == Playable.movie_id, Title.id == Season.title_id)
            )
            .where(
                ViewingProgress.user_id == user.id,
                ViewingProgress.position_ms.is_not(None),
                Title.published.is_(True),
            )
        )
        if mode == "continue":
            query = query.where(
                ViewingProgress.completed.is_(False),
                ViewingProgress.position_ms > 0,
                available_playable(Playable.id == ViewingProgress.playable_id).is_not(
                    None
                ),
            )
        rows = list(
            db.execute(
                query.order_by(
                    ViewingProgress.updated_at.desc(), ViewingProgress.playable_id
                )
                .offset((page - 1) * size)
                .limit(size + 1)
            )
        )
        return HistoryPage(
            items=[
                HistoryItem(
                    **saved(title).model_dump(),
                    playable_id=row.playable_id,
                    position_ms=row.position_ms or 0,
                    duration_ms=row.duration_ms or 0,
                    completed=row.completed,
                    season=season,
                    episode=episode,
                )
                for row, title, season, episode in rows[:size]
            ],
            has_next=len(rows) > size,
        )

    @router.delete("/history/{playable_id}", status_code=204)
    def delete_progress(playable_id: UUID, request: Request, db: Db) -> Response:
        user = owner(request, db, True)
        row = db.get(ViewingProgress, (user.id, playable_id))
        if row and row.position_ms is not None:
            row.revision = uuid4()
            row.position_ms = None
            row.duration_ms = None
            row.completed = False
            row.updated_at = None
        db.commit()
        return Response(status_code=204)

    return router
