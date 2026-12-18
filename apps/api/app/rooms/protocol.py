from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator


class Create(BaseModel):
    model_config = ConfigDict(extra="forbid")
    playable_id: UUID


class Join(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invitation: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


class RoomView(BaseModel):
    id: UUID
    playable_id: UUID
    role: Literal["host", "participant"]
    expires_at: datetime


class Created(RoomView):
    invitation: str


class Participant(BaseModel):
    id: UUID
    display_name: str
    role: Literal["host", "participant"]
    online: bool = False


class PlaybackState(BaseModel):
    sequence: int
    position_ms: int
    playing: bool
    anchored_at_ms: int


class Snapshot(BaseModel):
    version: Literal[1] = 1
    type: Literal["snapshot"] = "snapshot"
    room: RoomView
    playback: PlaybackState
    participants: list[Participant]


class Ping(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1]
    type: Literal["ping"]
    echo: int | None = Field(default=None, strict=True, ge=0, le=9007199254740991)


class Pong(BaseModel):
    version: Literal[1] = 1
    type: Literal["pong"] = "pong"

    echo: int | None = None
    server_at_ms: int | None = None


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1]
    type: Literal["playback_command"]
    action: Literal["play", "pause", "seek"]
    base_sequence: int = Field(strict=True, ge=0, le=9007199254740990)
    position_ms: int | None = Field(default=None, strict=True, ge=0, le=86_400_000)

    @model_validator(mode="after")
    def seek_position(self) -> "Command":
        if (self.action == "seek") != (self.position_ms is not None):
            raise ValueError("Only seek commands carry a position")
        return self


class PlaybackResult(BaseModel):
    version: Literal[1] = 1
    type: Literal["playback_result"] = "playback_result"
    accepted: bool
    reason: Literal["stale", "forbidden", "out_of_range"] | None = None
    playback: PlaybackState


incoming: TypeAdapter[Ping | Command] = TypeAdapter(
    Annotated[Ping | Command, Field(discriminator="type")]
)
