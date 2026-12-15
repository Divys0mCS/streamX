from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket
from fastapi.responses import FileResponse

from hub import CAPACITY, LIMIT, Hub, Peer

ROOT = Path(__file__).resolve().parent
PORT = 8040
HOST = "127.0.0.1"


def create_app(hub: Hub, port: int = PORT) -> FastAPI:
    app = FastAPI(openapi_url=None)
    origins = {f"http://{HOST}:{port}", f"http://localhost:{port}"}
    pending = 0

    @app.get("/health")
    async def health() -> dict[str, int | str]:
        return {"status": "ok", "connections": len(hub.peers)}

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(
            ROOT / "index.html",
            headers={
                "Content-Security-Policy": f"default-src 'self'; connect-src ws://{HOST}:{port} ws://localhost:{port}; frame-ancestors 'none'; base-uri 'none'"
            },
        )

    @app.get("/client.js")
    async def client() -> FileResponse:
        return FileResponse(ROOT / "client.js", media_type="text/javascript")

    @app.get("/style.css")
    async def style() -> FileResponse:
        return FileResponse(ROOT / "style.css", media_type="text/css")

    @app.websocket("/ws")
    async def connect(ws: WebSocket) -> None:
        nonlocal pending
        values = ws.headers.getlist("origin")
        if (
            len(values) != 1
            or values[0] not in origins
            or len(hub.peers) + pending >= CAPACITY
        ):
            await ws.close()
            return
        pending += 1
        try:
            await ws.accept()
        finally:
            pending -= 1
        await hub.session(Peer(ws))

    return app


def config(hub: Hub, port: int = PORT) -> uvicorn.Config:
    return uvicorn.Config(
        create_app(hub, port),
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
    uvicorn.Server(config(Hub())).run()
