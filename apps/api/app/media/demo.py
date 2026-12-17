"""Generate synthetic fixtures and run the independent loopback demo origin."""

import argparse
import os
import subprocess
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request, Response
from starlette.middleware.cors import CORSMiddleware

from .hls import deliver_hls
from .storage import deliver
from .validation import inspect_mp4

NAMES = ("monsoon-demo.mp4", "signal-demo.mp4", "ledger-demo.mp4", "sunday-demo.mp4")


def generate(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for index, name in enumerate(NAMES):
        path = folder / name
        if not path.exists():
            color = ("white", "cyan", "yellow", "lime")[index]
            clock = rf"drawtext=font=monospace:text='STREAMX DEMO {index + 1}  %{{pts\:hms}}':x=12:y=12:fontsize=24:fontcolor={color}:box=1:boxcolor=black"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-n",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=640x360:rate=24",
                    "-f",
                    "lavfi",
                    "-i",
                    f"sine=frequency={440 + 60 * index}:sample_rate=48000",
                    "-t",
                    "20",
                    "-vf",
                    clock,
                    "-pix_fmt",
                    "yuv420p",
                    "-c:v",
                    "libx264",
                    "-threads",
                    "2",
                    "-preset",
                    "veryfast",
                    "-c:a",
                    "aac",
                    "-metadata:s:a:0",
                    f"language={'hin' if index in (0, 2, 3) else 'eng'}",
                    "-movflags",
                    "+faststart",
                    str(path),
                ],
                check=True,
                timeout=60,
            )
        info = inspect_mp4(path)
        print(name, *(info[k] for k in ("size", "duration_ms", "width", "height")))


def origin(folder: Path) -> FastAPI:
    file = folder.resolve() / "signal-demo.mp4"
    app = FastAPI(docs_url=None, openapi_url=None)
    allowed = os.getenv("STREAMX_DEMO_WEB_ORIGIN", "http://127.0.0.1:3000")
    from urllib.parse import urlsplit

    parts = urlsplit(allowed)
    if (
        parts.scheme != "http"
        or parts.hostname not in {"127.0.0.1", "localhost"}
        or allowed != f"http://{parts.netloc}"
        or parts.username
    ):
        raise ValueError("Expected a loopback web origin")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[allowed],
        allow_methods=["GET", "HEAD"],
        allow_headers=["Range"],
    )

    @app.api_route("/signal-demo.mp4", methods=["GET", "HEAD"])
    def media(request: Request) -> Response:
        if request.headers.get("cookie") or request.headers.get("authorization"):
            return Response(status_code=400)
        try:
            stream = file.open("rb")
        except OSError:
            return Response(status_code=404)
        size = os.fstat(stream.fileno()).st_size
        return deliver(
            stream, size, request.headers.get("range"), request.method == "HEAD"
        )

    @app.api_route("/signal-hls/{name}", methods=["GET", "HEAD"])
    def hls_media(request: Request, name: str) -> Response:
        if request.headers.get("cookie") or request.headers.get("authorization"):
            return Response(status_code=400)
        folder = file.parent / "signal-hls"
        try:
            return deliver_hls(
                folder, name, request.headers.get("range"), request.method == "HEAD"
            )
        except (OSError, ValueError):
            return Response(status_code=404)

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("generate", "serve"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    if args.command == "generate":
        generate(args.directory)
    else:
        uvicorn.run(
            origin(args.directory),
            host="127.0.0.1",
            port=8175,
            access_log=False,
            proxy_headers=False,
        )


if __name__ == "__main__":
    main()
