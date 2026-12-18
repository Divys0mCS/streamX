"""Private room operations and bounded, session-authenticated presence."""

import asyncio
from collections import Counter, deque
from contextlib import suppress
from time import monotonic, time
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import ValidationError
from redis import Redis
from redis.asyncio import Redis as AsyncRedis
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool
from starlette.types import Message

from ..auth.routes import resolve, unauthorized
from ..auth.security import TOKEN, AuthError, Cookies, csrf_for
from ..db.session import request_session
from . import service
from .protocol import (
    Command,
    Create,
    Created,
    Join,
    Ping,
    PlaybackResult,
    Pong,
    RoomView,
    Snapshot,
    incoming,
)

Db = Annotated[Session, Depends(request_session)]
PREFIX = "streamx:rooms:v1:"
MAX_SOCKETS = 48
FRAME_BYTES = 1024
CHECK_SECONDS = 5
HEARTBEAT_TIMEOUT = 45
PRESENCE_TTL = 60


def channel(room: UUID) -> str:
    return PREFIX + "events:" + room.hex


def notify(store: Redis, room: UUID) -> None:
    # Mutations are durable in PostgreSQL. A missed invalidation is recovered by polling.
    with suppress(RedisError):
        store.publish(channel(room), "changed")


def router_for(origins: list[str]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/rooms", tags=["Rooms"])
    cookies = Cookies(origins)
    connections = 0
    user_connections: Counter[UUID] = Counter()

    def identify(request: Request, db: Session, write: bool = False) -> UUID:
        raw = cookies.cookie(request, cookies.session)
        if raw is None:
            raise unauthorized()
        if write:
            cookies.validate(request, csrf_for(raw))
        context = resolve(db, raw, lock=write)
        if context is None:
            raise unauthorized()
        return context[1].id

    def store_for(request: Request, user: UUID) -> Redis:
        store: Redis | None = request.app.state.room_store
        if store is None:
            raise AuthError(503, "ROOMS_OFFLINE", "Room service unavailable.")
        key = PREFIX + "action:" + user.hex
        try:
            with store.pipeline() as pipe:
                pipe.incr(key)
                pipe.expire(key, 60, nx=True)
                count, _ = pipe.execute()
        except RedisError:
            raise AuthError(503, "ROOMS_OFFLINE", "Room service unavailable.") from None
        if count > 24:
            raise AuthError(
                429, "ROOM_RATE", "Wait before trying another room operation."
            )
        return store

    @router.get("")
    def mine(request: Request, db: Db) -> list[RoomView]:
        return service.mine(db, identify(request, db))

    @router.post("", status_code=201)
    def create(body: Create, request: Request, db: Db) -> Created:
        user = identify(request, db, write=True)
        store_for(request, user)
        room = service.create(db, user, body.playable_id)
        db.commit()
        return room

    @router.post("/join")
    def join(body: Join, request: Request, db: Db) -> RoomView:
        user = identify(request, db, write=True)
        store = store_for(request, user)
        room = service.join(db, user, body.invitation)
        db.commit()
        notify(store, room.id)
        return room

    def depart(request: Request, db: Session, room_id: UUID, close: bool) -> Response:
        user = identify(request, db, write=True)
        store = store_for(request, user)
        service.exit_room(db, user, room_id, close)
        db.commit()
        notify(store, room_id)
        return Response(status_code=204)

    @router.post("/{room_id}/leave", status_code=204)
    def leave(room_id: UUID, request: Request, db: Db) -> Response:
        return depart(request, db, room_id, False)

    @router.delete("/{room_id}", status_code=204)
    def close(room_id: UUID, request: Request, db: Db) -> Response:
        return depart(request, db, room_id, True)

    @router.websocket("/{room_id}/socket")
    async def socket(websocket: WebSocket, room_id: UUID) -> None:
        nonlocal connections
        headers = websocket.headers.getlist("origin")
        raw = websocket.cookies.get(cookies.session, "")
        if (
            len(headers) != 1
            or headers[0] not in cookies.origins
            or not TOKEN.fullmatch(raw)
        ):
            await websocket.close(code=1008)
            return
        factory: sessionmaker[Session] | None = websocket.app.state.database_sessions
        store: AsyncRedis | None = websocket.app.state.room_async_store
        if factory is None or store is None or connections >= MAX_SOCKETS:
            await websocket.close(code=1013)
            return
        connections += 1
        presence_key = PREFIX + "presence:" + room_id.hex
        presence: str | None = None
        receiver: asyncio.Task[Message] | None = None
        owner: UUID | None = None

        def read() -> Snapshot:
            with factory() as db:
                return service.snapshot(db, raw, room_id)

        def identity() -> UUID:
            with factory() as db:
                context = resolve(db, raw)
                if context is None:
                    raise unauthorized()
                return context[1].id

        def apply(message: Command) -> PlaybackResult:
            with factory.begin() as db:
                return service.command(db, raw, room_id, message)

        async def touch(member: str) -> None:
            stamp = time()
            async with store.pipeline() as pipe:
                pipe.zremrangebyscore(presence_key, "-inf", stamp)
                pipe.zadd(presence_key, {member: stamp + PRESENCE_TTL})
                pipe.expire(presence_key, PRESENCE_TTL)
                await pipe.execute()

        try:
            await run_in_threadpool(read)
            authenticated = await run_in_threadpool(identity)
            if user_connections[authenticated] >= 4:
                await websocket.close(code=1013)
                return
            owner = authenticated
            user_connections[owner] += 1
            member = owner.hex + ":" + uuid4().hex
            async with store.pubsub() as sub:
                await sub.subscribe(channel(room_id))
                presence = member
                await touch(member)
                await store.publish(channel(room_id), "changed")
                await websocket.accept()
                receiver = asyncio.create_task(websocket.receive())
                heartbeat = monotonic()
                samples: deque[float] = deque()
                emitted = ""
                checked = 0.0
                dirty = True
                while True:
                    now = monotonic()
                    if now - heartbeat >= HEARTBEAT_TIMEOUT:
                        await websocket.close(code=1008)
                        return
                    if receiver.done():
                        frame = receiver.result()
                        if frame["type"] == "websocket.disconnect":
                            return
                        body = frame.get("text")
                        if (
                            not isinstance(body, str)
                            or len(body.encode()) > FRAME_BYTES
                        ):
                            await websocket.close(code=1009)
                            return
                        while samples and now - samples[0] >= 10:
                            samples.popleft()
                        if len(samples) >= 12:
                            await websocket.close(code=1008)
                            return
                        samples.append(now)
                        message = incoming.validate_json(body)
                        if isinstance(message, Ping):
                            heartbeat = now
                            await touch(member)
                            pong = Pong(
                                echo=message.echo,
                                server_at_ms=int(time() * 1000)
                                if message.echo is not None
                                else None,
                            )
                            outgoing = pong.model_dump_json(exclude_none=True)
                        else:
                            result = await run_in_threadpool(apply, message)
                            if result.accepted:
                                with suppress(RedisError):
                                    await store.publish(channel(room_id), "changed")
                            outgoing = result.model_dump_json()
                        await asyncio.wait_for(websocket.send_text(outgoing), 3)
                        receiver = asyncio.create_task(websocket.receive())
                    if now - checked >= CHECK_SECONDS or (
                        dirty and now - checked >= 0.5
                    ):
                        state = await run_in_threadpool(read)
                        active = await store.zrangebyscore(presence_key, time(), "+inf")
                        online = {entry.partition(":")[0] for entry in active}
                        for participant in state.participants:
                            participant.online = participant.id.hex in online
                        payload = state.model_dump_json()
                        if payload != emitted:
                            await asyncio.wait_for(websocket.send_text(payload), 3)
                            emitted = payload
                        checked = monotonic()
                        dirty = False
                    if await sub.get_message(
                        ignore_subscribe_messages=True, timeout=0.25
                    ):
                        dirty = True
        except AuthError as exc:
            await websocket.close(code=4401 if exc.status == 401 else 4404)
        except ValidationError:
            await websocket.close(code=1008)
        except (RedisError, SQLAlchemyError, TimeoutError):
            await websocket.close(code=1013)
        except (WebSocketDisconnect, OSError):
            pass
        finally:
            connections -= 1
            if owner is not None:
                user_connections[owner] -= 1
                if not user_connections[owner]:
                    del user_connections[owner]
            if receiver is not None:
                receiver.cancel()
                with suppress(asyncio.CancelledError, WebSocketDisconnect):
                    await receiver
            if presence is not None:
                with suppress(RedisError):
                    await store.zrem(presence_key, presence)
                    await store.publish(channel(room_id), "changed")

    return router
