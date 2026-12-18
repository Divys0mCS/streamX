"""Private room operations and bounded, session-authenticated presence."""

import asyncio
import json
import logging
from collections import Counter, deque
from contextlib import suppress
from time import monotonic, time
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    Request,
    Query,
    Path,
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

from ..auth.routes import now, resolve, unauthorized
from ..auth.security import TOKEN, AuthError, Cookies, csrf_for
from ..db.session import request_session
from . import chat, service
from .models import Membership, Report, Room
from .protocol import (
    ChatPage,
    ChatPreference,
    ChatResult,
    ChatSend,
    Invite,
    ReportMessage,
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

logger = logging.getLogger("uvicorn.error")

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

    def token(request: Request) -> str:
        raw = cookies.cookie(request, cookies.session)
        if raw is None:
            raise unauthorized()
        return raw

    def write_room(
        request: Request, db: Session, room_id: UUID
    ) -> tuple[Room, UUID, Redis]:
        raw = token(request)
        cookies.validate(request, csrf_for(raw))
        room, member = service.membership(db, raw, room_id, lock=True)
        return room, member.user_id, store_for(request, member.user_id)

    @router.post("/{room_id}/invitation")
    def rotate(room_id: UUID, request: Request, db: Db) -> Invite:
        room, user, _ = write_room(request, db, room_id)
        chat.host_only(room, user)
        result = service.issue(room)
        db.commit()
        return result

    @router.delete("/{room_id}/invitation", status_code=204)
    def revoke(room_id: UUID, request: Request, db: Db) -> Response:
        room, user, _ = write_room(request, db, room_id)
        chat.host_only(room, user)
        room.invitation_expires_at = None
        db.commit()
        return Response(status_code=204)

    @router.post("/{room_id}/members/{target}/preference", status_code=204)
    def preference(
        room_id: UUID, target: UUID, body: ChatPreference, request: Request, db: Db
    ) -> Response:
        room, user, store = write_room(request, db, room_id)
        chat.preference(db, room, user, target, body)
        db.commit()
        notify(store, room_id)
        return Response(status_code=204)

    @router.post("/{room_id}/members/{target}/{action}", status_code=204)
    def manage(
        room_id: UUID,
        target: UUID,
        action: Literal["remove", "restore"],
        request: Request,
        db: Db,
    ) -> Response:
        room, user, store = write_room(request, db, room_id)
        chat.host_only(room, user)
        member = db.get(Membership, (room_id, target))
        if member is None or target == room.host_id:
            raise service.available()
        if action == "remove" and member.removed_at is None:
            member.removed_at = now()
            room.invitation_expires_at = None
        elif action == "restore" and member.removed_at is not None:
            db.delete(member)
        db.commit()
        notify(store, room_id)
        return Response(status_code=204)

    @router.get("/{room_id}/chat")
    def history(
        room_id: UUID,
        request: Request,
        db: Db,
        before: Annotated[int | None, Query(ge=1, le=9007199254740991)] = None,
        review: bool = False,
    ) -> ChatPage:
        room, member = service.membership(db, token(request), room_id)
        return chat.history(db, room, member.user_id, before, review)

    @router.delete("/{room_id}/chat/{message_id}", status_code=204)
    def moderate(
        room_id: UUID,
        message_id: Annotated[int, Path(ge=1, le=9007199254740991)],
        request: Request,
        db: Db,
    ) -> Response:
        room, user, store = write_room(request, db, room_id)
        chat.host_only(room, user)
        db.delete(chat.message_for(db, room, message_id))
        room.chat_revision += 1
        db.commit()
        notify(store, room_id)
        return Response(status_code=204)

    @router.post("/{room_id}/chat/{message_id}/report", status_code=204)
    def report(
        room_id: UUID,
        message_id: Annotated[int, Path(ge=1, le=9007199254740991)],
        body: ReportMessage,
        request: Request,
        db: Db,
    ) -> Response:
        room, user, store = write_room(request, db, room_id)
        message = chat.message_for(db, room, message_id)
        if message.author_id == user or message.author_id in chat.hidden(
            db, room_id, user
        ):
            raise AuthError(404, "MESSAGE_UNAVAILABLE", "Message unavailable.")
        if db.get(Report, (message_id, user)) is None:
            db.add(Report(message_id=message_id, reporter_id=user, reason=body.reason))
            room.chat_revision += 1
        db.commit()
        notify(store, room_id)
        return Response(status_code=204)

    @router.get("/{room_id}/status", status_code=204)
    def status(room_id: UUID, request: Request, db: Db) -> Response:
        service.membership(db, token(request), room_id)
        return Response(status_code=204)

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
        started = monotonic()
        sent_snapshots = 0
        end = "disconnect"

        async def stop(code: int, reason: str) -> None:
            nonlocal end
            end = reason
            with suppress(WebSocketDisconnect, OSError):
                await websocket.close(code=code)

        presence_key = PREFIX + "presence:" + room_id.hex
        presence: str | None = None
        receiver: asyncio.Task[Message] | None = None
        owner: UUID | None = None
        access: UUID | None = None

        def read() -> Snapshot:
            with factory() as db:
                return service.snapshot(db, raw, room_id, access)

        def identity() -> tuple[UUID, UUID]:
            with factory() as db:
                _, member = service.membership(db, raw, room_id)
                return member.user_id, member.access_id

        def apply(message: Command) -> PlaybackResult:
            with factory.begin() as db:
                return service.command(db, raw, room_id, message, access)

        def send_chat(message: ChatSend) -> None:
            with factory.begin() as db:
                room, member = service.membership(
                    db, raw, room_id, lock=True, access=access
                )
                chat.send(db, room, member, message.text)

        async def touch(member: str) -> None:
            stamp = time()
            async with store.pipeline() as pipe:
                pipe.zremrangebyscore(presence_key, "-inf", stamp)
                pipe.zadd(presence_key, {member: stamp + PRESENCE_TTL})
                pipe.expire(presence_key, PRESENCE_TTL)
                await pipe.execute()

        try:
            authenticated, access = await run_in_threadpool(identity)
            if user_connections[authenticated] >= 4:
                await stop(1013, "capacity")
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
                refresh = False
                while True:
                    now = monotonic()
                    if now - heartbeat >= HEARTBEAT_TIMEOUT:
                        await stop(1013, "heartbeat_timeout")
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
                            await stop(1009, "frame_size")
                            return
                        while samples and now - samples[0] >= 10:
                            samples.popleft()
                        if len(samples) >= 12:
                            await stop(1008, "frame_rate")
                            return
                        samples.append(now)
                        try:
                            message = incoming.validate_json(body)
                        except ValidationError:
                            await stop(1008, "invalid_frame")
                            return
                        if isinstance(message, Ping):
                            heartbeat = now
                            refresh = refresh or message.refresh
                            if message.corrections and message.drift_ms is not None:
                                logger.info(
                                    json.dumps(
                                        {
                                            "event": "room_sync_sample",
                                            "corrections": message.corrections,
                                            "max_drift_ms": message.drift_ms,
                                        }
                                    )
                                )
                            await touch(member)
                            pong = Pong(
                                echo=message.echo,
                                server_at_ms=int(time() * 1000)
                                if message.echo is not None
                                else None,
                            )
                            outgoing = pong.model_dump_json(exclude_none=True)
                        elif isinstance(message, ChatSend):
                            key = PREFIX + "chat-rate:" + owner.hex
                            async with store.pipeline() as pipe:
                                pipe.incr(key)
                                pipe.expire(key, 10, nx=True)
                                count, _ = await pipe.execute()
                            if count <= 6:
                                await run_in_threadpool(send_chat, message)
                                with suppress(RedisError):
                                    await store.publish(channel(room_id), "changed")
                                outgoing = ChatResult(accepted=True).model_dump_json()
                            else:
                                outgoing = ChatResult(
                                    accepted=False, reason="rate"
                                ).model_dump_json()
                        else:
                            result = await run_in_threadpool(apply, message)
                            if result.accepted:
                                with suppress(RedisError):
                                    await store.publish(channel(room_id), "changed")
                            outgoing = result.model_dump_json()
                        await asyncio.wait_for(websocket.send_text(outgoing), 3)
                        receiver = asyncio.create_task(websocket.receive())
                    if (
                        refresh
                        or now - checked >= CHECK_SECONDS
                        or (dirty and now - checked >= 0.5)
                    ):
                        state = await run_in_threadpool(read)
                        active = await store.zrangebyscore(presence_key, time(), "+inf")
                        online = {entry.partition(":")[0] for entry in active}
                        for participant in state.participants:
                            participant.online = (
                                not participant.removed and participant.id.hex in online
                            )
                        payload = state.model_dump_json()
                        if refresh or payload != emitted:
                            emitted = payload
                            sent_snapshots += 1
                            state.delivery = sent_snapshots
                            await asyncio.wait_for(
                                websocket.send_text(state.model_dump_json()), 3
                            )
                        refresh = False
                        checked = monotonic()
                        dirty = False
                    if await sub.get_message(
                        ignore_subscribe_messages=True, timeout=0.25
                    ):
                        dirty = True
        except AuthError as exc:
            await stop(4401 if exc.status == 401 else 4404, "access_ended")
        except ValidationError:
            await stop(1008, "invalid_frame")
        except (RedisError, SQLAlchemyError, TimeoutError):
            await stop(1013, "dependency_unavailable")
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
                with suppress(asyncio.CancelledError, WebSocketDisconnect, OSError):
                    await receiver
            if presence is not None:
                with suppress(RedisError):
                    await store.zrem(presence_key, presence)
                    await store.publish(channel(room_id), "changed")
            if owner is not None:
                logger.info(
                    json.dumps(
                        {
                            "event": "room_socket_closed",
                            "reason": end,
                            "duration_ms": round((monotonic() - started) * 1000),
                            "snapshots": sent_snapshots,
                        }
                    )
                )

    return router
