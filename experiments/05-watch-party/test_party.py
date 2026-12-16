import json
import unittest
from typing import Any
from unittest.mock import AsyncMock
from urllib.request import urlopen
from urllib.error import HTTPError
from uuid import uuid4

from fastapi import WebSocket
from websockets.sync.client import connect
from websockets.sync.connection import Connection
from websockets.exceptions import InvalidStatus
from websockets.typing import Origin

from party_test_server import running
from rooms import Peer, Room, Rooms, GRACE, SEATS
from package_vod import validate, OUTPUT


def wire(kind: str, **payload: Any) -> str:
    return json.dumps(dict(v=1, type=kind, event_id=str(uuid4()), payload=payload))


def receive(c: Connection, kind: str) -> dict[str, Any]:
    msg: dict[str, Any] = json.loads(c.recv(timeout=3))
    assert msg["type"] == kind, (msg["type"], kind)
    return dict(msg["payload"])


def request(c: Connection, kind: str, expect: str, **payload: Any) -> dict[str, Any]:
    c.send(wire(kind, **payload))
    return receive(c, expect)


class Model(unittest.TestCase):
    def test_position(self) -> None:
        room = Room("id", "host", 20, 3, True, rate=1.5)
        self.assertEqual(room.at(22), 6)
        self.assertEqual(room.at(100), 60)
        room.update(25, False, -5)
        self.assertEqual(room.at(99), 0)
        with self.assertRaises(ValueError):
            room.update(25, False, float("nan"))

    def test_end_and_replay(self) -> None:
        now = 10.0
        rooms = Rooms(lambda: now)
        peer = Peer(AsyncMock(spec=WebSocket))
        rooms.handle(peer, wire("room.create"))
        rooms.handle(peer, wire("playback.play", revision=0))
        now += 60
        rooms.tick()
        rooms.tick()
        assert peer.room
        self.assertEqual(
            (peer.room.playing, peer.room.position, peer.room.revision), (False, 60, 2)
        )
        rooms.handle(peer, wire("playback.play", revision=2))
        self.assertEqual(peer.room.at(now + 1), 1)

    def test_grace_and_empty_cleanup(self) -> None:
        now = 0.0
        hub = Rooms(lambda: now)
        host = Peer(AsyncMock(spec=WebSocket))
        hub.handle(host, wire("room.create"))
        hub.leave(host)
        self.assertEqual(len(hub.rooms), 1)
        now += GRACE
        hub.tick()
        self.assertFalse(hub.rooms)

    def test_slow_peer(self) -> None:
        slow, good = [Peer(AsyncMock(spec=WebSocket)) for _ in range(2)]
        hub = Rooms()
        hub.handle(slow, wire("room.create"))
        assert slow.room
        hub.handle(good, wire("room.join", room_id=slow.room.id))
        good.queue.get_nowait()
        for _ in range(35):
            slow.room.broadcast(hub.event("playback.state"))
            good.queue.get_nowait()
        self.assertEqual(slow.code, 1013)
        self.assertFalse(good.stop.is_set())

    def test_media(self) -> None:
        validate(OUTPUT)


class Network(unittest.TestCase):
    def setUp(self) -> None:
        self.url, _ = self.enterContext(running())
        self.ws = self.url.replace("http:", "ws:") + "/ws"

    def client(self) -> Connection:
        return self.enterContext(
            connect(
                self.ws,
                origin=Origin(self.url),
                proxy=None,
                open_timeout=2,
                close_timeout=1,
            )
        )

    def pair(self) -> tuple[Connection, Connection, dict[str, Any], dict[str, Any]]:
        host, guest = self.client(), self.client()
        a = request(host, "room.create", "room.snapshot")
        b = request(guest, "room.join", "room.snapshot", room_id=a["room_id"])
        joined = receive(host, "room.participant_joined")
        self.assertNotIn("token", joined)
        self.assertEqual(a["host_id"], a["participant_id"])
        self.assertNotEqual(b["participant_id"], a["host_id"])
        self.assertEqual(joined["count"], 2)
        return host, guest, a, b

    def test_propagation_and_revision(self) -> None:
        a, b, _, _ = self.pair()
        for rev, (kind, args) in enumerate(
            [
                ("play", {}),
                ("pause", {}),
                ("seek", {"position": 44}),
                ("seek", {"position": 5}),
                ("seek", {"position": 90}),
            ]
        ):
            result = request(
                a, "playback." + kind, "playback.state", revision=rev, **args
            )
            self.assertEqual(result, receive(b, "playback.state"))
            self.assertEqual(result["revision"], rev + 1)
            self.assertEqual(result["playing"], kind == "play")
            if args:
                self.assertEqual(result["position"], min(60, args["position"]))
        self.assertEqual(
            request(a, "playback.play", "error", revision=0)["code"], "stale_revision"
        )
        self.assertEqual(receive(a, "playback.state")["revision"], 5)

    def test_authorization_and_invalid(self) -> None:
        a, b, _, _ = self.pair()
        for kind in ("play", "pause", "seek"):
            args = {"position": 4} if kind == "seek" else {}
            self.assertEqual(
                request(b, "playback." + kind, "error", revision=0, **args)["code"],
                "host_only",
            )
        for bad in (
            "{",
            wire("room.join", role="host"),
            wire("playback.seek", revision=0, position=float("inf")),
            wire("playback.seek", revision=0, position=float("nan")),
            wire("playback.play", revision=True),
            wire("playback.play", revision=0, host_id="x"),
        ):
            a.send(bad)
            self.assertEqual(receive(a, "error")["code"], "invalid_event")
        self.assertEqual(
            request(a, "playback.play", "playback.state", revision=0)["revision"], 1
        )

    def test_isolation(self) -> None:
        a, b, _, _ = self.pair()
        other = self.client()
        standalone = request(other, "room.create", "room.snapshot")
        request(a, "playback.seek", "playback.state", revision=0, position=17)
        self.assertEqual(receive(b, "playback.state")["position"], 17)
        state = request(other, "playback.play", "playback.state", revision=0)
        self.assertEqual(state["room_id"], standalone["room_id"])
        self.assertEqual(state["position"], 0)

    def test_resume_and_host_policy(self) -> None:
        a, b, host, guest = self.pair()
        info = dict(room_id=host["room_id"], token=host["token"])
        self.assertEqual(
            request(self.client(), "room.join", "error", **info)["code"],
            "session_active",
        )
        request(a, "playback.play", "playback.state", revision=0)
        receive(b, "playback.state")
        a.close()
        left = receive(b, "room.participant_left")
        self.assertFalse(left["playing"])
        self.assertEqual(left["revision"], 2)
        self.assertEqual(
            request(b, "playback.play", "error", revision=2)["code"], "host_only"
        )
        c = self.client()
        self.assertEqual(
            request(c, "room.join", "error", room_id=host["room_id"], token="0" * 64)[
                "code"
            ],
            "session_expired",
        )
        self.assertEqual(
            request(c, "room.join", "room.snapshot", **info)["participant_id"],
            host["host_id"],
        )
        receive(b, "room.participant_joined")
        b.close()
        receive(c, "room.participant_left")
        request(c, "playback.seek", "playback.state", revision=2, position=19)
        d = self.client()
        restored = request(
            d,
            "room.join",
            "room.snapshot",
            room_id=host["room_id"],
            token=guest["token"],
        )
        self.assertEqual(restored["participant_id"], guest["participant_id"])
        self.assertEqual(restored["position"], 19)
        receive(c, "room.participant_joined")
        request(c, "room.leave", "room.leave")
        self.assertEqual(receive(d, "room.leave")["reason"], "host_left")
        with urlopen(self.url + "/health", timeout=2) as response:
            self.assertEqual(json.load(response)["rooms"], 0)

    def test_capacity(self) -> None:
        host = self.client()
        info = request(host, "room.create", "room.snapshot")
        for _ in range(SEATS - 1):
            request(
                self.client(), "room.join", "room.snapshot", room_id=info["room_id"]
            )
        self.assertEqual(
            request(self.client(), "room.join", "error", room_id=info["room_id"])[
                "code"
            ],
            "room_full",
        )

    def test_origin_and_assets(self) -> None:
        with self.assertRaises(InvalidStatus):
            connect(self.ws, origin=Origin("http://example.invalid"), proxy=None)
        for path in ("/party.py", "/%2e%2e/party.py", "/output/part00.ts"):
            with self.assertRaises(HTTPError):
                urlopen(self.url + path, timeout=2)
        for path, mime in (
            ("/index.m3u8", "application/vnd.apple.mpegurl"),
            ("/part29.ts", "video/mp2t"),
        ):
            with urlopen(self.url + path, timeout=2) as response:
                self.assertEqual(response.headers.get_content_type(), mime)

    def test_restart(self) -> None:
        with running() as (url, _):
            with connect(
                url.replace("http:", "ws:") + "/ws", origin=Origin(url), proxy=None
            ) as ws:
                old = request(ws, "room.create", "room.snapshot")
        self.assertEqual(
            request(
                self.client(),
                "room.join",
                "error",
                room_id=old["room_id"],
                token=old["token"],
            )["code"],
            "room_not_found",
        )
