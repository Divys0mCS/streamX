import re
from math import ceil

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.orm import Session

from ..db.models import Title
from ..media.resolver import official_for_title
from . import repository
from .schemas import Filters, PublicTitle, TitlePage


def serialize(row: RowMapping) -> PublicTitle:
    values = dict(row)
    values["playback_available"] = values["playable_id"] is not None
    for field in ("genres", "countries", "audio", "subtitles"):
        values[field] = values[field] or []
    for field in ("poster", "backdrop"):
        if not re.fullmatch(r"/art/[a-z0-9-]+\.(jpg|png|webp)", values[field]):
            values[field] = "/art/catalogue-placeholder.svg"
    return PublicTitle.model_validate(values)


def list_titles(db: Session, filters: Filters) -> TitlePage:
    if repository.reference_errors(db, filters):
        raise HTTPException(422)
    terms = repository.predicates(filters)
    count = db.scalar(select(func.count()).select_from(Title).where(*terms)) or 0
    rows = db.execute(repository.page_query(filters, terms)).mappings()
    pages = ceil(count / filters.page_size)
    return TitlePage(
        items=[serialize(row) for row in rows],
        total=count,
        page=filters.page,
        page_size=filters.page_size,
        pages=pages,
        has_next=filters.page < min(pages, 1000),
        has_previous=filters.page > 1,
    )


def get_title(db: Session, slug: str) -> PublicTitle:
    row = (
        db.execute(
            repository.projection().where(Title.slug == slug, Title.published.is_(True))
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise HTTPException(404)
    result = serialize(row)
    result.official_destination = official_for_title(db, result.id)
    return result
