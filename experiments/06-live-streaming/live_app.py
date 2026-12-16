import re
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import Response
from starlette.middleware.trustedhost import TrustedHostMiddleware

from pipeline import parse
from supervisor import ROOT, Live

HOST = "127.0.0.1"
PORT = 8060


def build(
    port: int = PORT, width: int = 640, height: int = 360, fps: int = 24
) -> FastAPI:
    live = Live()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        live.monitor.start()
        try:
            yield
        finally:
            live.stop_event.set()
            live.monitor.join(6)
            live.stop()

    app = FastAPI(openapi_url=None, lifespan=lifespan)
    app.state.live = live
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=[HOST, "localhost"])

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"state": live.state, "session": live.session}

    @app.get("/diagnostics")
    def diagnostics(response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        return live.info()

    @app.post("/control/{action}")
    def control(action: str, request: Request) -> dict[str, str]:
        if (
            request.headers.getlist("origin") != [f"http://{request.headers['host']}"]
            or request.headers["host"] not in (f"{HOST}:{port}", f"localhost:{port}")
            or request.headers.get("x-live") != "1"
        ):
            raise HTTPException(403)
        if action not in ("start", "restart", "stop"):
            raise HTTPException(404)
        with live.lock:
            if time.monotonic() - live.last_action < 0.5:
                raise HTTPException(429)
            live.last_action = time.monotonic()
            if action == "stop":
                live.stop()
            elif action == "restart" or not live.folder:
                live.start(width, height, fps)
            return health()

    def send(name: str, mime: str) -> Response:
        file = ROOT / name
        if (
            file.resolve() != file
            or not file.is_file()
            or file.stat().st_size > 4000000
        ):
            raise HTTPException(404)
        return Response(
            file.read_bytes(),
            media_type=mime,
            headers={
                "Cache-Control": "no-store",
                "Content-Security-Policy": "default-src 'self'; media-src 'self' blob:; worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'",
                "Cross-Origin-Resource-Policy": "same-origin",
            },
        )

    @app.get("/media/{session}/{name}")
    def media(session: str, name: str) -> Response:
        if not re.fullmatch("[0-9a-f]{24}", session):
            raise HTTPException(404)
        with live.lock:
            if session != live.session:
                raise HTTPException(410)
            if live.state != "online":
                raise HTTPException(503)
            relative = live.path.name + "/" + name
            if name == "live.m3u8":
                result = send(relative, "application/vnd.apple.mpegurl")
                parse(bytes(result.body).decode())
                return result
            match = re.fullmatch(r"part(0|[1-9]\d{0,9})\.ts", name)
            if not match:
                raise HTTPException(404)
            if (
                not (live.path / name).exists()
                and int(match[1]) < live.timings[-1]["sequence"]
            ):
                raise HTTPException(410)
            return send(relative, "video/mp2t")

    @app.get("/")
    @app.get("/{name}")
    def assets(name: str = "index.html") -> Response:
        if name == "hls.min.js":
            return send("node_modules/hls.js/dist/hls.min.js", "text/javascript")
        types = {
            "index.html": "text/html",
            "live.js": "text/javascript",
            "live.css": "text/css",
        }
        if name not in types:
            raise HTTPException(404)
        return send(name, types[name])

    return app


if __name__ == "__main__":
    import argparse

    from pipeline import commands

    cli = argparse.ArgumentParser()
    for key, default in (("width", 640), ("height", 360), ("fps", 24)):
        cli.add_argument("--" + key, type=int, default=default)
    profile = vars(cli.parse_args())
    commands(PORT, **profile)
    uvicorn.run(build(**profile), host=HOST, port=PORT, access_log=False)
