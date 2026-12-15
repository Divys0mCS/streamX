"""Run real Uvicorn on a free loopback port for integration tests."""

import socket
from contextlib import contextmanager
from threading import Thread
from time import monotonic, sleep
from collections.abc import Iterator

from uvicorn import Server
from app import HOST, config
from hub import Hub


@contextmanager
def running(interval: float = 5.0) -> Iterator[tuple[str, Server]]:
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
        server = Server(config(Hub(interval), port))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 5
            while not server.started:
                if not thread.is_alive() or monotonic() > deadline:
                    raise RuntimeError("Server startup failed")
                sleep(0.01)
            yield f"http://{HOST}:{port}", server
        finally:
            server.should_exit = True
            thread.join(7)
            if thread.is_alive():
                raise RuntimeError("Server did not stop")
