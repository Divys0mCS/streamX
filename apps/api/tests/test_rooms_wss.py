"""Authenticated upgrade through a loopback TLS-terminating relay."""

# ruff: noqa: F811
import asyncio
import json
import shutil
import socket
import ssl
import subprocess
from contextlib import suppress
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from uuid import UUID

import pytest
import uvicorn
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus
from websockets.typing import Origin

from app.main import create_app
from test_database import engine, seeded  # noqa: F401
from test_identity import ORIGIN, client
from test_playback import files, setup  # noqa: F401
from test_rooms import BASE, room, rooms_redis, signed_in  # noqa: F401


def test_wss_upgrade_through_tls_relay(
    setup: tuple[UUID, UUID, object],
    rooms_redis: None,
    tmp_path: Path,
) -> None:
    if not shutil.which("openssl"):
        pytest.skip("OpenSSL is required for the loopback TLS fixture")
    certificate = tmp_path / "localhost.pem"
    key = tmp_path / "localhost.key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost",
            "-keyout",
            str(key),
            "-out",
            str(certificate),
        ],
        check=True,
        timeout=10,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    server_tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_tls.load_cert_chain(certificate, key)
    client_tls = ssl.create_default_context(cafile=str(certificate))

    with client() as host, socket.socket() as listener:
        signed_in(host)
        identifier, _ = room(host, setup[0])
        secret = host.cookies.get("__Host-streamx_session")
        assert secret
        listener.bind(("127.0.0.1", 0))
        upstream_port = int(listener.getsockname()[1])
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(), log_level="warning", access_log=False, ws_max_size=4096
            )
        )
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 4
            while not server.started:
                assert thread.is_alive() and monotonic() < deadline
                sleep(0.02)

            async def forward(
                reader: asyncio.StreamReader, writer: asyncio.StreamWriter
            ) -> None:
                incoming, outgoing = await asyncio.open_connection(
                    "127.0.0.1", upstream_port
                )

                async def pipe(
                    source: asyncio.StreamReader, target: asyncio.StreamWriter
                ) -> None:
                    while data := await source.read(4096):
                        target.write(data)
                        await target.drain()

                tasks = [
                    asyncio.create_task(pipe(reader, outgoing)),
                    asyncio.create_task(pipe(incoming, writer)),
                ]
                try:
                    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
                    for stream in (outgoing, writer):
                        stream.close()
                        with suppress(OSError):
                            await stream.wait_closed()

            async def verify() -> None:
                async with await asyncio.start_server(
                    forward, "127.0.0.1", 0, ssl=server_tls
                ) as relay:
                    port = relay.sockets[0].getsockname()[1]
                    endpoint = f"wss://localhost:{port}{BASE}/{identifier}/socket"
                    cookie = {"Cookie": f"__Host-streamx_session={secret}"}
                    async with connect(
                        endpoint,
                        origin=Origin(ORIGIN),
                        ssl=client_tls,
                        additional_headers=cookie,
                        proxy=None,
                    ) as connection:
                        payload = json.loads(
                            await asyncio.wait_for(connection.recv(), 4)
                        )
                        assert payload["room"]["id"] == identifier
                        assert payload["delivery"] == 1
                    with pytest.raises(InvalidStatus) as denied:
                        async with connect(
                            endpoint,
                            origin=Origin("https://example.com"),
                            ssl=client_tls,
                            additional_headers=cookie,
                            proxy=None,
                        ):
                            pytest.fail("Foreign Origin obtained a proxied socket")
                    assert denied.value.response.status_code == 403

            asyncio.run(verify())
        finally:
            server.should_exit = True
            thread.join(6)
            assert not thread.is_alive()
