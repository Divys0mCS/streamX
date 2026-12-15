"""One asyncio event loop owns all membership and outgoing queues."""

import asyncio
from protocol import parse, PongEvent
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from time import monotonic
from typing import Any
from uuid import uuid4

from fastapi import WebSocket, WebSocketDisconnect

LIMIT = 4096
CAPACITY = 16
RATE = 10
DEPTH = 32
SEND_TIMEOUT = 2.0
Event = dict[str, Any]


def event(kind: str, sender: str, **payload: object) -> Event:
    return dict(
        v=1,
        type=kind,
        event_id=str(uuid4()),
        sender_id=sender,
        server_time=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        payload=payload,
    )


@dataclass
class Peer:
    ws: WebSocket
    id: str = field(default_factory=lambda: str(uuid4()))
    queue: asyncio.Queue[Event] = field(default_factory=lambda: asyncio.Queue(DEPTH))
    stopped: asyncio.Event = field(default_factory=asyncio.Event)
    code: int = 1000
    pending: str | None = None
    arrivals: deque[float] = field(default_factory=deque)

    def stop(self, code: int) -> None:
        if not self.stopped.is_set():
            self.code = code
            self.stopped.set()

    def offer(self, item: Event) -> None:
        if self.stopped.is_set():
            return
        try:
            self.queue.put_nowait(item)
        except asyncio.QueueFull:
            self.stop(1013)

    async def write(self) -> None:
        while True:
            item = await self.queue.get()
            await asyncio.wait_for(self.ws.send_json(item), SEND_TIMEOUT)


class Hub:
    def __init__(self, interval: float = 5.0) -> None:
        self.peers: dict[str, Peer] = {}
        self.interval = interval

    def broadcast(self, item: Event, exclude: str | None = None) -> None:
        for peer in self.peers.values():
            if peer.id != exclude:
                peer.offer(item)

    def register(self, peer: Peer) -> None:
        if peer.id in self.peers or any(p.ws is peer.ws for p in self.peers.values()):
            raise ValueError("duplicate connection")
        self.peers[peer.id] = peer
        count = len(self.peers)
        peer.offer(
            event(
                "connection.accepted",
                peer.id,
                count=count,
                interval_ms=round(self.interval * 1000),
            )
        )
        self.broadcast(
            event("connection.joined", peer.id, count=count), exclude=peer.id
        )

    def remove(self, peer: Peer) -> None:
        if self.peers.get(peer.id) is peer:
            del self.peers[peer.id]
            self.broadcast(event("connection.left", peer.id, count=len(self.peers)))

    async def heartbeat(self, peer: Peer) -> None:
        while True:
            await asyncio.sleep(self.interval)
            if peer.pending:
                peer.stop(4001)
                return
            ping = event("heartbeat.ping", "server")
            peer.pending = ping["event_id"]
            peer.offer(ping)

    async def read(self, peer: Peer) -> None:
        while not peer.stopped.is_set():
            frame = await peer.ws.receive()
            if frame["type"] == "websocket.disconnect":
                return
            text = frame.get("text")
            if text is None:
                peer.stop(1003)
                return
            if len(text.encode()) > LIMIT:
                peer.stop(1009)
                return
            now = monotonic()
            while peer.arrivals and now - peer.arrivals[0] >= 1:
                peer.arrivals.popleft()
            if len(peer.arrivals) >= RATE:
                peer.stop(1008)
                return
            peer.arrivals.append(now)
            try:
                data = parse(text)
            except ValueError as exc:
                peer.offer(event("error", "server", code=str(exc)))
                continue
            if isinstance(data, PongEvent):
                if data.payload.ping_id == peer.pending:
                    peer.pending = None
                else:
                    peer.offer(event("error", "server", code="invalid_pong"))
            else:
                self.broadcast(
                    event(
                        "message.received",
                        peer.id,
                        text=data.payload.text,
                        request_id=data.event_id,
                    )
                )

    async def session(self, peer: Peer) -> None:
        self.register(peer)
        tasks = [
            asyncio.create_task(job)
            for job in (
                self.read(peer),
                peer.write(),
                self.heartbeat(peer),
                peer.stopped.wait(),
            )
        ]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except TimeoutError:
            peer.stop(1013)
        except (WebSocketDisconnect, OSError, RuntimeError):
            peer.stop(1011)
        finally:
            self.remove(peer)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            try:
                await asyncio.wait_for(peer.ws.close(code=peer.code), SEND_TIMEOUT)
            except (WebSocketDisconnect, OSError, RuntimeError, TimeoutError):
                pass
