import asyncio
import json
from contextlib import ExitStack
from time import monotonic, sleep
from typing import Any
from unittest import TestCase, IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch
from urllib.request import urlopen
from uuid import UUID, uuid4

from fastapi import WebSocket
from websockets.sync.client import connect
from websockets.sync.connection import Connection
from websockets.typing import Origin
from websockets.exceptions import ConnectionClosed, InvalidStatus

from hub import CAPACITY, DEPTH, RATE, Hub, Peer, event
from local_server import running


def packet(kind: str = "message.send", **payload: object) -> str:
    return json.dumps(dict(v=1, type=kind, event_id=str(uuid4()), payload=payload))


class Network(TestCase):
    def setUp(self) -> None:
        self.url, self.server = self.enterContext(running())
        self.ws = self.url.replace("http:", "ws:") + "/ws"

    def count(self) -> int:
        with urlopen(self.url + "/health", timeout=2) as response:
            data = json.load(response)
            self.assertEqual(data["status"], "ok")
            return int(data["connections"])

    def receive(self, c: Connection, kind: str) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(c.recv(timeout=3))
        self.assertEqual(data["v"], 1)
        self.assertEqual(data["type"], kind)
        UUID(data["event_id"])
        self.assertTrue(data["server_time"].endswith("+00:00"))
        return data

    def join(self) -> tuple[Connection, str]:
        c = self.enterContext(
            connect(
                self.ws,
                origin=Origin(self.url),
                proxy=None,
                open_timeout=2,
                close_timeout=1,
            )
        )
        ack = self.receive(c, "connection.accepted")
        return c, str(UUID(ack["sender_id"]))

    def closed(self, c: Connection, code: int) -> None:
        with self.assertRaises(ConnectionClosed):
            c.recv(timeout=3)
        self.assertEqual(c.close_code, code)

    def test_membership_broadcast_and_close(self) -> None:
        self.assertEqual(self.count(), 0)
        a, aid = self.join()
        b, bid = self.join()
        self.assertNotEqual(aid, bid)
        self.assertEqual(self.count(), 2)
        self.assertEqual(self.receive(a, "connection.joined")["sender_id"], bid)
        for sender, sid in ((a, aid), (b, bid)):
            msg = packet(text="hello")
            sender.send(msg)
            result = self.receive(a, "message.received")
            self.assertEqual(result, self.receive(b, "message.received"))
            self.assertEqual(result["sender_id"], sid)
            self.assertEqual(
                result["payload"],
                dict(text="hello", request_id=json.loads(msg)["event_id"]),
            )
        b.close()
        self.assertEqual(b.close_code, 1000)
        self.assertEqual(self.receive(a, "connection.left")["payload"]["count"], 1)
        self.assertEqual(self.count(), 1)

    def test_abrupt_loss(self) -> None:
        a, _ = self.join()
        b, bid = self.join()
        self.receive(a, "connection.joined")
        b.socket.shutdown(2)
        b.socket.close()
        self.assertEqual(self.receive(a, "connection.left")["sender_id"], bid)
        self.assertEqual(self.count(), 1)

    def test_three_clients(self) -> None:
        a, _ = self.join()
        b, _ = self.join()
        c, _ = self.join()
        for client in (a, a, b):
            self.receive(client, "connection.joined")
        c.send(packet(text="broadcast"))
        results = [self.receive(client, "message.received") for client in (a, b, c)]
        self.assertEqual(results, [results[0]] * 3)
        self.assertEqual(results[0]["payload"]["text"], "broadcast")

    def test_origin(self) -> None:
        for origin in (None, "https://example.invalid", self.url + ".invalid"):
            with self.assertRaises(InvalidStatus) as failure:
                connect(
                    self.ws,
                    origin=Origin(origin) if origin else None,
                    proxy=None,
                    open_timeout=2,
                )
            self.assertEqual(failure.exception.response.status_code, 403)
        self.assertEqual(self.count(), 0)

    def test_schema(self) -> None:
        c, _ = self.join()
        valid = json.loads(packet(text="hello"))
        for bad in (
            "{",
            "[]",
            packet("unknown"),
            packet(text=" "),
            packet(text="a" * 501),
            json.dumps(dict(valid, sender_id="fake")),
            json.dumps(dict(valid, server_time="fake")),
            json.dumps(dict(valid, v=True)),
            json.dumps(dict(valid, event_id="x")),
        ):
            c.send(bad)
            self.receive(c, "error")
        c.send(packet(text="ok"))
        self.receive(c, "message.received")

    def test_error_is_private(self) -> None:
        a, _ = self.join()
        b, _ = self.join()
        self.receive(a, "connection.joined")
        a.send('{"v":1,"v":1}')
        self.assertEqual(self.receive(a, "error")["payload"]["code"], "invalid_json")
        a.send(packet(text="next"))
        self.assertEqual(self.receive(b, "message.received")["payload"]["text"], "next")

    def test_limits(self) -> None:
        for data, code in ((b"bytes", 1003), ("a" * 4097, 1009)):
            c, _ = self.join()
            c.send(data)
            self.closed(c, code)

    def test_rate(self) -> None:
        c, _ = self.join()
        for _ in range(RATE):
            c.send("bad")
            self.receive(c, "error")
        c.send("bad")
        self.closed(c, 1008)

    def test_capacity(self) -> None:
        with ExitStack() as stack:
            for _ in range(CAPACITY):
                stack.enter_context(
                    connect(
                        self.ws,
                        origin=Origin(self.url),
                        proxy=None,
                        max_queue=64,
                        close_timeout=1,
                    )
                )
            self.assertEqual(self.count(), CAPACITY)
            with self.assertRaises(InvalidStatus) as failure:
                self.join()
            self.assertEqual(failure.exception.response.status_code, 403)

    def test_heartbeat_and_stale(self) -> None:
        with running(0.25) as (url, _):
            with connect(
                url.replace("http:", "ws:") + "/ws", origin=Origin(url), proxy=None
            ) as c:
                self.receive(c, "connection.accepted")
                ping = self.receive(c, "heartbeat.ping")
                c.send(packet("heartbeat.pong", ping_id=ping["event_id"]))
                self.receive(c, "heartbeat.ping")
                c.send(packet("heartbeat.pong", ping_id=ping["event_id"]))
                self.receive(c, "error")
                self.closed(c, 4001)
                deadline = monotonic() + 2
                while monotonic() < deadline:
                    with urlopen(url + "/health", timeout=1) as response:
                        if json.load(response)["connections"] == 0:
                            return
                    sleep(0.01)
                self.fail("stale connection still registered")

    def test_shutdown(self) -> None:
        c, _ = self.join()
        self.server.should_exit = True
        self.closed(c, 1012)


class Isolation(IsolatedAsyncioTestCase):
    def test_duplicate_registration(self) -> None:
        hub = Hub()
        original = Peer(AsyncMock(spec=WebSocket))
        hub.register(original)
        for duplicate in (
            original,
            Peer(original.ws),
            Peer(AsyncMock(spec=WebSocket), id=original.id),
        ):
            with self.assertRaises(ValueError):
                hub.register(duplicate)
        hub.remove(duplicate)
        self.assertIs(hub.peers[original.id], original)
        self.assertEqual(original.queue.qsize(), 1)

    async def test_overflow_and_duplicate_cleanup(self) -> None:
        hub = Hub()
        slow = Peer(AsyncMock(spec=WebSocket))
        healthy = Peer(AsyncMock(spec=WebSocket))
        hub.register(slow)
        hub.register(healthy)
        healthy.queue.get_nowait()
        for _ in range(DEPTH + 1):
            hub.broadcast(event("message.received", "test", text="hi"))
            self.assertEqual(healthy.queue.get_nowait()["type"], "message.received")
        self.assertTrue(slow.stopped.is_set())
        self.assertEqual(slow.code, 1013)
        self.assertEqual(slow.queue.qsize(), DEPTH)
        hub.remove(slow)
        hub.remove(slow)
        self.assertEqual(healthy.queue.qsize(), 1)
        self.assertFalse(healthy.stopped.is_set())

    async def test_writer_failure_and_timeout(self) -> None:
        async def stall(*args: object) -> None:
            await asyncio.sleep(10)

        for side_effect, code in ((OSError(), 1011), (stall, 1013)):
            hub = Hub()
            good = Peer(AsyncMock(spec=WebSocket))
            hub.register(good)
            ws = AsyncMock(spec=WebSocket)
            ws.receive.side_effect = stall
            ws.send_json.side_effect = side_effect
            with patch("hub.SEND_TIMEOUT", 0.05):
                await asyncio.wait_for(hub.session(Peer(ws)), 1)
            ws.close.assert_awaited_once_with(code=code)
            self.assertEqual(list(hub.peers), [good.id])
            hub.broadcast(event("message.received", "test", text="still alive"))
            self.assertEqual(
                [good.queue.get_nowait()["type"] for _ in range(4)],
                [
                    "connection.accepted",
                    "connection.joined",
                    "connection.left",
                    "message.received",
                ],
            )
