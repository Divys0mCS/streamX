"""Only the two client-originated event types may enter the hub."""

import json
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
)

Identifier = Annotated[
    str, Field(pattern=r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
]


class StrictModel(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Envelope(StrictModel):
    v: int = Field(ge=1, le=1)
    event_id: Identifier


class Message(StrictModel):
    text: str = Field(min_length=1, max_length=500)

    @field_validator("text")
    @classmethod
    def printable(cls, value: str) -> str:
        if not value.strip() or not value.isprintable():
            raise ValueError("invalid_text")
        return value


class Pong(StrictModel):
    ping_id: Identifier


class SendEvent(Envelope):
    type: Literal["message.send"]
    payload: Message


class PongEvent(Envelope):
    type: Literal["heartbeat.pong"]
    payload: Pong


CLIENT: TypeAdapter[SendEvent | PongEvent] = TypeAdapter(
    Annotated[SendEvent | PongEvent, Field(discriminator="type")]
)


def unique(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def parse(text: str) -> SendEvent | PongEvent:
    try:
        data = json.loads(text, object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise ValueError("invalid_json") from None
    try:
        return CLIENT.validate_python(data)
    except ValidationError as exc:
        error = exc.errors(include_input=False)[0]
        code = "invalid_event"
        if error["type"] == "union_tag_invalid":
            code = "unsupported_type"
        elif "event_id" in error["loc"]:
            code = "invalid_id"
        elif "payload" in error["loc"]:
            code = (
                "invalid_pong"
                if error["loc"][0] == "heartbeat.pong"
                else "invalid_text"
            )
        raise ValueError(code) from None
