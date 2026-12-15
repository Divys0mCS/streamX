"""Single-loop room state. No await between permission check, mutation and fan-out."""

import asyncio
import hashlib
import json
import math
import secrets
from collections import deque
from dataclasses import dataclass, field
from time import monotonic
from typing import Any, Annotated, Callable
from uuid import uuid4

from fastapi import WebSocket
from pydantic import BaseModel, ConfigDict, Field

DURATION = 60.0
GRACE = 15.0
ROOM_LIMIT = 8
SEATS = 6
Identifier = Annotated[
    str, Field(pattern=r"^[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$")
]
Event = dict[str, Any]


class Empty(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Join(Empty):
    room_id: str = Field(pattern="^[A-F0-9]{12}$")
    token: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")


class Command(Empty):
    revision: int = Field(ge=0, le=2**53 - 1)


class Seek(Command):
    position: float


class Pong(Empty):
    ping_id: Identifier


class Envelope(Empty):
    v: int = Field(ge=1, le=1)
    type: str
    event_id: Identifier
    payload: Event


SCHEMAS: dict[str, type[Empty]] = {
    "room.create": Empty,
    "room.join": Join,
    "room.leave": Empty,
    "playback.play": Command,
    "playback.pause": Command,
    "playback.seek": Seek,
    "clock.sync.request": Empty,
    "heartbeat.pong": Pong,
}


def unique(items: list[tuple[str, Any]]) -> Event:
    if len(dict(items)) != len(items):
        raise ValueError
    return dict(items)


def digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


@dataclass(eq=False)
class Peer:
    ws: WebSocket
    queue: asyncio.Queue[Event] = field(default_factory=lambda: asyncio.Queue(32))
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    code: int = 1000
    ping: str | None = None
    room: "Room | None" = None
    identity: str = ""
    arrivals: deque[float] = field(default_factory=deque)

    def close(self, code: int) -> None:
        if not self.stop.is_set():
            self.code = code
            self.stop.set()

    def offer(self, event: Event) -> None:
        if self.stop.is_set():
            return
        try:
            self.queue.put_nowait(event)
        except asyncio.QueueFull:
            self.close(1013)


@dataclass
class Seat:
    key: bytes
    peer: Peer | None
    expires: float = 0


@dataclass
class Room:
    id: str
    host: str
    anchor: float
    position: float = 0
    playing: bool = False
    revision: int = 0
    rate: float = 1
    seats: dict[str, Seat] = field(default_factory=dict)

    def at(self, now: float) -> float:
        elapsed = max(0, now - self.anchor) if self.playing else 0
        return min(DURATION, self.position + self.rate * elapsed)

    def update(self, now: float, playing: bool, position: float) -> None:
        if not math.isfinite(position):
            raise ValueError
        self.position = min(DURATION, max(0.0, position))
        self.playing = playing and self.position < DURATION
        self.anchor = now
        self.revision += 1

    def snapshot(self, now: float) -> Event:
        active = [key for key, seat in self.seats.items() if seat.peer]
        return dict(
            room_id=self.id,
            media_id="timecode-60",
            host_id=self.host,
            participants=active,
            count=len(active),
            position=self.at(now),
            playing=self.playing,
            rate=self.rate,
            revision=self.revision,
            anchor=now,
        )

    def broadcast(self, event: Event, skip: Peer | None = None) -> None:
        for seat in self.seats.values():
            if seat.peer and seat.peer is not skip:
                seat.peer.offer(event)


class Rooms:
    def __init__(self, clock: Callable[[], float] = monotonic) -> None:
        self.clock = clock
        self.rooms: dict[str, Room] = {}

    def event(self, kind: str, request: str | None = None, **payload: Any) -> Event:
        return dict(
            v=1,
            event_id=str(uuid4()),
            type=kind,
            request_id=request,
            server_time=self.clock(),
            payload=payload,
        )

    def end_room(self, room: Room, request: str | None = None) -> None:
        del self.rooms[room.id]
        for seat in room.seats.values():
            if seat.peer:
                seat.peer.room = None
                seat.peer.offer(self.event("room.leave", request, reason="host_left"))
        room.seats.clear()

    def tick(self) -> None:
        now = self.clock()
        for room in list(self.rooms.values()):
            for uid, seat in list(room.seats.items()):
                if seat.peer is None and now >= seat.expires:
                    if uid == room.host:
                        self.end_room(room)
                        break
                    del room.seats[uid]
            else:
                if room.playing and room.at(now) >= DURATION:
                    room.update(now, False, DURATION)
                    room.broadcast(self.event("playback.state", **room.snapshot(now)))

    def leave(self, peer: Peer, request: str | None = None) -> None:
        room = peer.room
        if not room:
            return
        peer.room = None
        uid = peer.identity
        now = self.clock()
        if request:
            if uid == room.host:
                self.end_room(room, request)
                return
            del room.seats[uid]
            peer.offer(self.event("room.leave", request, reason="left"))
        else:
            room.seats[uid].peer = None
            room.seats[uid].expires = now + GRACE
        if uid == room.host:
            room.update(now, False, room.at(now))
        room.broadcast(
            self.event(
                "room.participant_left",
                request,
                participant_id=uid,
                **room.snapshot(now),
            )
        )

    def admit(self, peer: Peer, body: Empty, request: str) -> None:
        now = self.clock()

        def reject(code: str) -> None:
            peer.offer(self.event("error", request, code=code))

        if peer.room:
            return reject("already_joined")
        uid = str(uuid4())
        token = secrets.token_hex(32)
        if isinstance(body, Join):
            found = self.rooms.get(body.room_id)
            if not found:
                return reject("room_not_found")
            room = found
            if body.token:
                key = digest(body.token)
                match = next(
                    (
                        k
                        for k, s in room.seats.items()
                        if secrets.compare_digest(s.key, key)
                    ),
                    None,
                )
                if not match:
                    return reject("session_expired")
                if room.seats[match].peer:
                    return reject("session_active")
                uid = match
                token = body.token
            elif len(room.seats) >= SEATS:
                return reject("room_full")
        else:
            if len(self.rooms) >= ROOM_LIMIT:
                return reject("room_limit")
            code = secrets.token_hex(6).upper()
            while code in self.rooms:
                code = secrets.token_hex(6).upper()
            room = Room(code, uid, now)
            self.rooms[code] = room
        peer.identity = uid
        peer.room = room
        room.seats[uid] = Seat(digest(token), peer)
        state = room.snapshot(now)
        peer.offer(
            self.event(
                "room.snapshot", request, participant_id=uid, token=token, **state
            )
        )
        room.broadcast(
            self.event("room.participant_joined", request, participant_id=uid, **state),
            peer,
        )

    def handle(self, peer: Peer, text: str) -> None:
        self.tick()
        request = None
        try:
            msg = Envelope.model_validate(json.loads(text, object_pairs_hook=unique))
            request = msg.event_id
            body = SCHEMAS[msg.type].model_validate(msg.payload)
        except (ValueError, KeyError, RecursionError, OverflowError):
            peer.offer(self.event("error", request, code="invalid_event"))
            return
        if msg.type == "clock.sync.request":
            peer.offer(self.event("clock.sync.response", request))
            return
        if isinstance(body, Pong):
            if peer.ping == body.ping_id:
                peer.ping = None
            else:
                peer.offer(self.event("error", request, code="invalid_pong"))
            return
        if msg.type in ("room.create", "room.join"):
            return self.admit(peer, body, request)
        room = peer.room
        if not room:
            peer.offer(self.event("error", request, code="not_joined"))
            return
        if msg.type == "room.leave":
            return self.leave(peer, request)
        assert isinstance(body, Command)
        now = self.clock()
        if peer.identity != room.host:
            peer.offer(self.event("error", request, code="host_only"))
            return
        if body.revision != room.revision:
            peer.offer(self.event("error", request, code="stale_revision"))
            peer.offer(self.event("playback.state", request, **room.snapshot(now)))
            return
        position = room.at(now)
        playing = room.playing
        if isinstance(body, Seek):
            position = body.position
        elif msg.type == "playback.play":
            playing = True
            if position >= DURATION:
                position = 0
        else:
            playing = False
        room.update(now, playing, position)
        room.broadcast(self.event("playback.state", request, **room.snapshot(now)))
