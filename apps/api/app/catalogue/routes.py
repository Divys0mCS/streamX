from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db.models import Title
from ..ingest.models import ImportedMetadata
from ..db.session import request_session
from . import repository, service
from .schemas import (
    Filters,
    PublicEpisode,
    PublicSeason,
    PublicTitle,
    ReferenceItem,
    References,
    Slug,
    TitlePage,
)

router = APIRouter(prefix="/api/v1/catalogue", tags=["Catalogue"])
Db = Annotated[Session, Depends(request_session)]
Page = Annotated[int, Query(ge=1, le=1000)]


@router.get("/titles")
@router.get("/search")
def titles(filters: Annotated[Filters, Query()], db: Db) -> TitlePage:
    return service.list_titles(db, filters)


@router.get("/titles/{slug}")
def title(slug: Slug, db: Db) -> PublicTitle:
    return service.get_title(db, slug)


@router.get("/references")
def references(db: Db) -> References:
    return References.model_validate(
        {key: repository.references(db, key) for key in repository.REFERENCES}
    )


@router.get("/{category}")
def metadata(
    category: Literal["genres", "industries", "languages", "countries"], db: Db
) -> list[ReferenceItem]:
    return repository.references(db, category)


@router.get("/titles/{slug}/seasons")
def seasons(slug: Slug, db: Db, page: Page = 1) -> list[PublicSeason]:
    rows = repository.seasons(db, slug, page)
    if rows is None:
        raise HTTPException(404)
    return [PublicSeason.model_validate(row) for row in rows]


@router.get("/seasons/{season_id}/episodes")
def episodes(
    season_id: UUID, db: Db, title_slug: Slug | None = None, page: Page = 1
) -> list[PublicEpisode]:
    rows = repository.episodes(db, season_id, title_slug, page)
    if rows is None:
        raise HTTPException(404)
    return [
        PublicEpisode.model_validate(row).model_copy(
            update={
                "playable_id": playable_id,
                "playback_available": playable_id is not None,
            }
        )
        for row, playable_id in rows
    ]


@router.get("/titles/{slug}/provider")
def provider(slug: Slug, db: Db) -> dict[str, object] | None:
    item = db.scalar(
        select(ImportedMetadata)
        .join(Title, Title.id == ImportedMetadata.title_id)
        .where(Title.slug == slug, Title.published.is_(True))
    )
    if not item:
        return None
    return {"kind": item.kind, "id": item.provider_id, "metadata": item.details}
