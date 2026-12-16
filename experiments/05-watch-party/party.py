"""Local HTTP media origin and independent JSON control endpoint."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from package_vod import OUTPUT, PLAYLIST, ROOT, SEGMENTS, checked, check_playlist
from rooms import Peer, Rooms

HOST = "127.0.0.1"
PORT = 8050
LIMIT = 4096
ASSETS = {
    "": (ROOT / "index.html", "text/html"),
    "party.js": (ROOT / "party.js", "text/javascript"),
    "sync.js": (ROOT / "sync.js", "text/javascript"),
    "style.css": (ROOT / "style.css", "text/css"),
    "hls.min.js": (ROOT / "node_modules/hls.js/dist/hls.min.js", "text/javascript"),
    PLAYLIST: (OUTPUT / PLAYLIST, "application/vnd.apple.mpegurl"),
    **{name: (OUTPUT / name, "video/mp2t") for name in SEGMENTS},
}


async def read(peer: Peer, rooms: Rooms) -> None:
    while not peer.stop.is_set():
        frame = await peer.ws.receive()
        if frame["type"] == "websocket.disconnect":
            return
        text = frame.get("text")
        if text is None or len(text.encode()) > LIMIT:
            peer.close(1003 if text is None else 1009)
            return
        now = rooms.clock()
        while peer.arrivals and now - peer.arrivals[0] >= 1:
            peer.arrivals.popleft()
        if len(peer.arrivals) >= 20:
            peer.close(1008)
            return
        peer.arrivals.append(now)
        rooms.handle(peer, text)


async def write(peer: Peer) -> None:
    while True:
        event = await peer.queue.get()
        await asyncio.wait_for(peer.ws.send_json(event), 2)


async def heartbeat(peer: Peer, rooms: Rooms) -> None:
    while True:
        await asyncio.sleep(5)
        if peer.ping:
            peer.close(4001)
            return
        ping = rooms.event("heartbeat.ping")
        peer.ping = ping["event_id"]
        peer.offer(ping)


async def sweep(rooms: Rooms) -> None:
    while True:
        await asyncio.sleep(0.1)
        rooms.tick()


def config(port: int = PORT) -> uvicorn.Config:
    rooms = Rooms()
    origins = {f"http://{host}:{port}" for host in (HOST, "localhost")}
    connections = 0

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        task = asyncio.create_task(sweep(rooms))
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            rooms.rooms.clear()

    app = FastAPI(openapi_url=None, lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict[str, int]:
        return {"rooms": len(rooms.rooms), "connections": connections}

    @app.api_route("/", methods=["GET", "HEAD"])
    @app.api_route("/{name}", methods=["GET", "HEAD"])
    def asset(name: str = "") -> Response:
        try:
            path, mime = ASSETS[name]
            if path.resolve() != path:
                raise ValueError
            data = checked(path).read_bytes()
        except (OSError, RuntimeError, ValueError, KeyError):
            raise HTTPException(404) from None
        if name == PLAYLIST:
            try:
                check_playlist(data.decode())
            except ValueError:
                raise HTTPException(422) from None
        return Response(
            data,
            media_type=mime,
            headers={
                "Cache-Control": "no-store",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Content-Security-Policy": f"default-src 'self'; connect-src 'self' ws://{HOST}:{port} ws://localhost:{port}; media-src 'self' blob:; worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'",
            },
        )

    @app.websocket("/ws")
    async def socket(ws: WebSocket) -> None:
        nonlocal connections
        values = ws.headers.getlist("origin")
        if len(values) != 1 or values[0] not in origins or connections >= 32:
            await ws.close()
            return
        connections += 1
        peer = Peer(ws)
        tasks: list[asyncio.Task[object]] = []
        try:
            await ws.accept()
            tasks = [
                asyncio.create_task(coro)
                for coro in (
                    read(peer, rooms),
                    write(peer),
                    heartbeat(peer, rooms),
                    peer.stop.wait(),
                )
            ]
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except TimeoutError:
            peer.close(1013)
        except (OSError, RuntimeError, WebSocketDisconnect):
            peer.close(1011)
        finally:
            connections -= 1
            rooms.leave(peer)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            try:
                await asyncio.wait_for(ws.close(code=peer.code), 2)
            except (OSError, RuntimeError, WebSocketDisconnect, TimeoutError):
                pass

    return uvicorn.Config(
        app,
        host=HOST,
        port=port,
        workers=1,
        ws="websockets-sansio",
        ws_max_size=LIMIT,
        ws_per_message_deflate=False,
        access_log=False,
        log_level="warning",
        timeout_graceful_shutdown=5,
    )


if __name__ == "__main__":
    uvicorn.Server(config()).run()
