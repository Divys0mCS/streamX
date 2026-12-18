from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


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


class Snapshot(BaseModel):
    version: Literal[1] = 1
    type: Literal["snapshot"] = "snapshot"
    room: RoomView
    participants: list[Participant]


class Ping(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1]
    type: Literal["ping"]


class Pong(BaseModel):
    version: Literal[1] = 1
    type: Literal["pong"] = "pong"
