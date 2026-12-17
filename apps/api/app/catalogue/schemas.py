"""Public catalogue contracts shared by listing, search and title details."""

from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,99}$")]
Kind = Literal["movie", "series", "tv"]
Year = Annotated[int, Field(ge=1888, le=2200)]


class Filters(BaseModel):
    model_config = ConfigDict(extra="forbid")
    industry: Slug | None = None
    type: Kind | None = None
    genres: Annotated[str | None, Field(max_length=512)] = None
    language: Slug | None = None
    country: Slug | None = None
    audio: Slug | None = None
    subtitles: Slug | None = None
    year: Year | None = None
    from_year: Year | None = Field(default=None, alias="from")
    to_year: Year | None = Field(default=None, alias="to")
    q: Annotated[
        str | None, StringConstraints(strip_whitespace=True, max_length=120)
    ] = None
    sort: Literal["popular", "added", "latest", "oldest", "rated", "az", "za"] = (
        "popular"
    )
    page: int = Field(1, ge=1, le=1000)
    page_size: int = Field(20, ge=1, le=50)

    @model_validator(mode="after")
    def check_range(self) -> Self:
        if self.q and any(ord(char) < 32 or ord(char) == 127 for char in self.q):
            raise ValueError("Search cannot contain control characters")
        lower, upper = self.from_year or 1888, self.to_year or 2200
        if lower > upper or (self.year is not None and not lower <= self.year <= upper):
            raise ValueError("Contradictory year filters")
        if self.genres is not None:
            import re

            if len(self.genre_list) > 20 or any(
                not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", g) for g in self.genre_list
            ):
                raise ValueError("Invalid genres")
        return self

    @property
    def genre_list(self) -> list[str]:
        return (
            list(dict.fromkeys(self.genres.split(",")))
            if self.genres is not None
            else []
        )


class ReferenceItem(BaseModel):
    slug: str
    name: str


class References(BaseModel):
    genres: list[ReferenceItem]
    industries: list[ReferenceItem]
    languages: list[ReferenceItem]
    countries: list[ReferenceItem]


class PublicTitle(BaseModel):
    id: UUID
    slug: str
    title: str
    description: str
    type: Kind
    industry: str
    genres: list[str]
    language: str
    audio: list[str]
    subtitles: list[str]
    countries: list[str]
    year: int
    duration_ms: int | None
    classification: str
    official_destination: str | None = None
    poster: str
    backdrop: str
    playback_available: bool = False
    playable_id: UUID | None = None


class TitlePage(BaseModel):
    items: list[PublicTitle]
    total: int
    page: int
    page_size: int
    pages: int
    has_next: bool
    has_previous: bool


class PublicSeason(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    number: int
    name: str


class PublicEpisode(PublicSeason):
    synopsis: str | None
    duration_ms: int | None
    playback_available: bool = False
    playable_id: UUID | None = None
