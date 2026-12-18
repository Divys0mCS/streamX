"""Two ASGI instances sharing real PostgreSQL and Redis."""

# ruff: noqa: F811
import os
from datetime import timedelta
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, update
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect
from test_database import engine, seeded  # noqa: F401
from test_identity import ORIGIN, address, client, headers, login, register
from test_playback import files, setup  # noqa: F401

from app.auth.models import LoginSession, User
from app.auth.routes import now
from app.db.models import Title
from app.rooms import chat
from app.rooms.models import Message, Room

BASE = "/api/v1/rooms"
WS = {"Origin": ORIGIN}


@pytest.fixture
def rooms_redis(monkeypatch: pytest.MonkeyPatch) -> None:
    value = os.getenv("STREAMX_TEST_ROOMS_REDIS_URL")
    if not value:
        pytest.skip("Set STREAMX_TEST_ROOMS_REDIS_URL to disposable local Redis")
    assert urlsplit(value).hostname in {"localhost", "127.0.0.1"}
    monkeypatch.setenv("STREAMX_ROOMS_REDIS_URL", value)


def signed_in(browser: TestClient) -> str:
    email = address()
    assert register(browser, email) == 202
    assert login(browser, email) == 200
    return email


def room(browser: TestClient, playable: UUID) -> tuple[str, str]:
    result = browser.post(
        BASE, headers=headers(browser), json={"playable_id": str(playable)}
    )
    assert result.status_code == 201, result.text
    return str(result.json()["id"]), str(result.json()["invitation"])


def test_room_presence_across_instances(
    setup: tuple[UUID, UUID, object], rooms_redis: None
) -> None:
    with client() as host, client() as guest:
        signed_in(host)
        signed_in(guest)
        assert host.post(BASE, json={"playable_id": str(setup[0])}).status_code == 403
        assert (
            host.post(
                BASE, headers=headers(host), json={"playable_id": str(uuid4())}
            ).status_code
            == 404
        )
        identifier, invitation = room(host, setup[0])
        other, _ = room(guest, setup[0])
        path = f"wss://localhost{BASE}/{identifier}/socket"
        with (
            pytest.raises(WebSocketDisconnect),
            host.websocket_connect(path, headers={"Origin": "https://example.com"}),
        ):
            pytest.fail("Foreign origin accepted")
        with (
            pytest.raises(WebSocketDisconnect),
            guest.websocket_connect(path, headers=WS),
        ):
            pytest.fail("Nonmember accepted")
        with (
            pytest.raises(WebSocketDisconnect),
            host.websocket_connect(f"wss://localhost{BASE}/{other}/socket", headers=WS),
        ):
            pytest.fail("A member of another room was accepted")
        with host.websocket_connect(path, headers=WS) as host_socket:
            initial = host_socket.receive_json()
            assert initial["version"] == 1 and initial["room"]["id"] == identifier
            assert [p["role"] for p in initial["participants"]] == ["host"]
            for _ in range(2):
                joined = guest.post(
                    BASE + "/join",
                    headers=headers(guest),
                    json={"invitation": invitation},
                )
                assert joined.status_code == 200
            member = host_socket.receive_json()
            assert len(member["participants"]) == 2
            with guest.websocket_connect(path, headers=WS) as guest_socket:
                assert guest_socket.receive_json()["room"]["role"] == "participant"
                online = host_socket.receive_json()
                assert all(p["online"] for p in online["participants"])
                guest_socket.send_json({"version": 1, "type": "ping"})
                assert guest_socket.receive_json() == {"version": 1, "type": "pong"}
                assert (
                    guest.delete(
                        f"{BASE}/{identifier}", headers=headers(guest)
                    ).status_code
                    == 403
                )
            offline = host_socket.receive_json()
            assert [
                p["online"]
                for p in offline["participants"]
                if p["role"] == "participant"
            ] == [False]
            assert (
                guest.post(
                    f"{BASE}/{identifier}/leave", headers=headers(guest)
                ).status_code
                == 204
            )
            assert len(host_socket.receive_json()["participants"]) == 1
            assert (
                host.post(
                    f"{BASE}/{identifier}/leave", headers=headers(host)
                ).status_code
                == 403
            )
            assert (
                host.delete(f"{BASE}/{identifier}", headers=headers(host)).status_code
                == 204
            )
            with pytest.raises(WebSocketDisconnect) as closed:
                host_socket.receive_json()
            assert closed.value.code == 4404
        assert (
            guest.post(
                BASE + "/join", headers=headers(guest), json={"invitation": invitation}
            ).status_code
            == 404
        )


@pytest.mark.parametrize(
    "action", ["logout", "expire", "unpublish", "oversize", "rate"]
)
def test_room_socket_rechecks(
    setup: tuple[UUID, UUID, object], rooms_redis: None, seeded: Engine, action: str
) -> None:
    with client() as host, client() as anonymous:
        email = signed_in(host)
        identifier, _ = room(host, setup[0])
        path = f"wss://localhost{BASE}/{identifier}/socket"
        with (
            pytest.raises(WebSocketDisconnect),
            anonymous.websocket_connect(path, headers=WS),
        ):
            pytest.fail("Anonymous socket accepted")
        with host.websocket_connect(path, headers=WS) as socket:
            assert socket.receive_json()["type"] == "snapshot"
            if action == "logout":
                assert (
                    host.post("/api/v1/auth/logout", headers=headers(host)).status_code
                    == 204
                )
            elif action == "expire":
                with seeded.begin() as connection:
                    connection.execute(
                        update(LoginSession)
                        .where(
                            LoginSession.user_id
                            == User.__table__.select()
                            .with_only_columns(User.id)
                            .where(User.email == email)
                            .scalar_subquery()
                        )
                        .values(
                            expires_at=now() - timedelta(seconds=1),
                            created_at=now() - timedelta(hours=1),
                        )
                    )
            elif action == "unpublish":
                with seeded.begin() as connection:
                    connection.execute(
                        update(Title)
                        .where(Title.slug == "the-last-monsoon")
                        .values(published=False)
                    )
            elif action == "oversize":
                socket.send_text("x" * 1025)
            else:
                for _ in range(12):
                    socket.send_json({"version": 1, "type": "ping"})
                    assert socket.receive_json()["type"] == "pong"
                socket.send_json({"version": 1, "type": "ping"})
            with pytest.raises(WebSocketDisconnect) as closed:
                socket.receive_json()
            assert (
                closed.value.code
                == {
                    "logout": 4401,
                    "expire": 4401,
                    "unpublish": 4404,
                    "oversize": 1009,
                    "rate": 1008,
                }[action]
            )
        if action == "unpublish":
            with seeded.begin() as connection:
                connection.execute(
                    update(Title)
                    .where(Title.slug == "the-last-monsoon")
                    .values(published=True)
                )


def test_authoritative_commands_across_instances(
    setup: tuple[UUID, UUID, object], rooms_redis: None
) -> None:
    with client() as host, client() as guest:
        signed_in(host)
        signed_in(guest)
        identifier, invitation = room(host, setup[0])
        path = f"wss://localhost{BASE}/{identifier}/socket"
        assert (
            guest.post(
                BASE + "/join", headers=headers(guest), json={"invitation": invitation}
            ).status_code
            == 200
        )

        def command(action: str, sequence: int, **data: int) -> dict[str, object]:
            return {
                "version": 1,
                "type": "playback_command",
                "action": action,
                "base_sequence": sequence,
                **data,
            }

        with host.websocket_connect(path, headers=WS) as control:
            assert control.receive_json()["playback"]["sequence"] == 0
            control.send_json(command("seek", 0, position_ms=1900))
            assert control.receive_json()["playback"]["position_ms"] == 1900
            assert control.receive_json()["playback"]["sequence"] == 1
            control.send_json(command("play", 1))
            played = control.receive_json()
            assert played["accepted"] and played["playback"]["playing"]
            assert control.receive_json()["playback"]["sequence"] == 2
            with guest.websocket_connect(path, headers=WS) as viewer:
                assert viewer.receive_json()["playback"] == played["playback"]
                assert control.receive_json()["type"] == "snapshot"  # guest presence
                viewer.send_json(command("pause", 2))
                assert viewer.receive_json()["reason"] == "forbidden"
                control.send_json(command("play", 1))
                assert control.receive_json()["reason"] == "stale"
                control.send_json(command("seek", 2, position_ms=999999))
                assert control.receive_json()["reason"] == "out_of_range"
                control.send_json(command("pause", 2))
                paused = control.receive_json()
                assert paused["accepted"] and not paused["playback"]["playing"]
                assert paused["playback"]["position_ms"] >= 1900
                assert paused["playback"]["sequence"] == 3
                assert viewer.receive_json()["playback"] == paused["playback"]
        with guest.websocket_connect(path, headers=WS) as viewer:
            assert viewer.receive_json()["playback"] == paused["playback"]


def test_invitation_lifecycle_and_removal(
    setup: tuple[UUID, UUID, object],
    rooms_redis: None,
    seeded: Engine,
) -> None:
    with client() as host, client() as guest:
        signed_in(host)
        signed_in(guest)
        room_id, expired = room(host, setup[0])
        base = f"{BASE}/{room_id}"

        def join_code(code: str) -> int:
            return int(
                guest.post(
                    BASE + "/join", headers=headers(guest), json={"invitation": code}
                ).status_code
            )

        with seeded.begin() as connection:
            connection.execute(
                update(Room)
                .where(Room.id == UUID(room_id))
                .values(invitation_expires_at=now() - timedelta(seconds=1))
            )
        assert join_code(expired) == 404
        invite = host.post(base + "/invitation", headers=headers(host)).json()[
            "invitation"
        ]
        assert join_code(invite) == 200
        assert (
            guest.delete(base + "/invitation", headers=headers(guest)).status_code
            == 403
        )
        assert (
            host.delete(base + "/invitation", headers=headers(host)).status_code == 204
        )
        assert join_code(invite) == 404
        path = "wss://localhost" + base + "/socket"
        with guest.websocket_connect(path, headers=WS) as socket:
            initial = socket.receive_json()
            target = next(
                p["id"] for p in initial["participants"] if p["role"] == "participant"
            )
            assert (
                host.post(
                    base + f"/members/{target}/remove", headers=headers(host)
                ).status_code
                == 204
            )
            with pytest.raises(WebSocketDisconnect) as closed:
                socket.receive_json()
            assert closed.value.code == 4404
        assert guest.get(base + "/chat").status_code == 404
        invite = host.post(base + "/invitation", headers=headers(host)).json()[
            "invitation"
        ]
        assert join_code(invite) == 404
        assert (
            host.post(
                base + f"/members/{target}/restore", headers=headers(host)
            ).status_code
            == 204
        )
        with (
            pytest.raises(WebSocketDisconnect),
            guest.websocket_connect(path, headers=WS),
        ):
            pytest.fail("Restoring invitation eligibility must not restore membership")
        assert join_code(invite) == 200


def test_room_chat_visibility_reports_and_retention(
    setup: tuple[UUID, UUID, object],
    rooms_redis: None,
    seeded: Engine,
) -> None:
    with client() as host, client() as guest, client() as outsider:
        signed_in(host)
        signed_in(guest)
        signed_in(outsider)
        room_id, invite = room(host, setup[0])
        base = BASE + "/" + room_id
        path = "wss://localhost" + base + "/socket"
        assert outsider.get(base + "/chat").status_code == 404
        assert (
            guest.post(
                BASE + "/join", headers=headers(guest), json={"invitation": invite}
            ).status_code
            == 200
        )

        with host.websocket_connect(path, headers=WS) as receiver:
            initial = receiver.receive_json()
            author = next(
                p["id"] for p in initial["participants"] if p["role"] == "host"
            )
            with guest.websocket_connect(path, headers=WS) as sender:
                sender.receive_json()
                assert receiver.receive_json()["chat_revision"] == 0
                sender.send_json(
                    {"version": 1, "type": "chat_send", "text": " <b>plain text</b> "}
                )
                assert sender.receive_json()["accepted"]
                assert receiver.receive_json()["chat_revision"] == 1
                row = host.get(base + "/chat").json()["items"][0]
                assert row["text"] == "<b>plain text</b>"
                assert (
                    guest.delete(
                        base + f"/chat/{row['id']}", headers=headers(guest)
                    ).status_code
                    == 403
                )
                assert (
                    host.post(
                        base + f"/chat/{row['id']}/report",
                        headers=headers(host),
                        json={"reason": "spam"},
                    ).status_code
                    == 204
                )
                assert (
                    host.get(base + "/chat?review=true").json()["items"][0]["reports"]
                    == 1
                )
                assert guest.get(base + "/chat?review=true").status_code == 403
                assert (
                    guest.post(
                        base + f"/members/{author}/preference",
                        headers=headers(guest),
                        json={"muted": False, "blocked": True},
                    ).status_code
                    == 204
                )
                assert host.get(base + "/chat").json()["items"] == []
                assert (
                    host.delete(
                        base + f"/chat/{row['id']}", headers=headers(host)
                    ).status_code
                    == 204
                )

        with Session(seeded) as db, db.begin():
            deadline = chat.cutoff()
            db.add(
                Message(
                    room_id=UUID(room_id),
                    author_id=UUID(author),
                    body="expired",
                    sent_at=deadline - timedelta(seconds=1),
                )
            )
            db.add_all(
                Message(
                    room_id=UUID(room_id), author_id=UUID(author), body=f"sample {i}"
                )
                for i in range(27)
            )
        latest = host.get(base + "/chat").json()
        older = host.get(base + "/chat", params={"before": latest["before"]}).json()
        assert len(latest["items"]) == 25 and len(older["items"]) == 2
        with Session(seeded) as db, db.begin():
            assert chat.purge_expired(db) >= 1


def test_chat_rate_shared_across_instances(
    setup: tuple[UUID, UUID, object],
    rooms_redis: None,
) -> None:
    with client() as first, client() as second:
        email = signed_in(first)
        assert login(second, email) == 200
        room_id, _ = room(first, setup[0])
        path = f"wss://localhost{BASE}/{room_id}/socket"
        with (
            first.websocket_connect(path, headers=WS) as a,
            second.websocket_connect(path, headers=WS) as b,
        ):
            a.receive_json()
            b.receive_json()
            for i in range(7):
                socket = a if i % 2 else b
                socket.send_json(
                    {"version": 1, "type": "chat_send", "text": f"message {i}"}
                )
                for _ in range(7):
                    event = socket.receive_json()
                    if event["type"] == "chat_result":
                        assert event["accepted"] is (i < 6)
                        if i == 6:
                            assert event["reason"] == "rate"
                        break
                else:
                    pytest.fail("No chat acknowledgment")
            b.send_json({"version": 1, "type": "chat_send", "text": "\n"})
            with pytest.raises(WebSocketDisconnect) as closed:
                b.receive_json()
            assert closed.value.code == 1008


def test_refresh_snapshot_and_expired_room_cleanup(
    setup: tuple[UUID, UUID, object],
    rooms_redis: None,
    seeded: Engine,
) -> None:
    from sqlalchemy.orm import sessionmaker

    from app.rooms.maintenance import purge_rooms

    with client() as host:
        signed_in(host)
        identifier, _ = room(host, setup[0])
        base = f"{BASE}/{identifier}"
        with host.websocket_connect(
            "wss://localhost" + base + "/socket", headers=WS
        ) as socket:
            initial = socket.receive_json()
            socket.send_json({"version": 1, "type": "ping", "echo": 1, "refresh": True})
            assert socket.receive_json()["echo"] == 1
            checkpoint = socket.receive_json()
            assert checkpoint["delivery"] == initial["delivery"] + 1
            assert checkpoint["playback"] == initial["playback"]
            assert host.get(base + "/status").status_code == 204
            with seeded.begin() as db:
                db.execute(
                    update(Room)
                    .where(Room.id == UUID(identifier))
                    .values(expires_at=now())
                )
            assert purge_rooms(sessionmaker(seeded)) >= 1
            assert host.get(base + "/status").status_code == 404
            with pytest.raises(WebSocketDisconnect) as closed:
                socket.receive_json()
            assert closed.value.code == 4404
