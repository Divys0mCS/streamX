"""Loopback server with a fixed resource map."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from pack import OUTPUT, PLAYLIST, ROOT, SEGMENTS, checked, check_playlist

ASSETS = {
    "/": (ROOT / "index.html", "text/html; charset=utf-8"),
    "/player.js": (ROOT / "player.js", "text/javascript"),
    "/hls.min.js": (ROOT / "node_modules/hls.js/dist/hls.min.js", "text/javascript"),
    "/" + PLAYLIST: (OUTPUT / PLAYLIST, "application/vnd.apple.mpegurl"),
    **{"/" + name: (OUTPUT / name, "video/mp2t") for name in SEGMENTS},
}


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def do_GET(self) -> None:
        self.respond(True)

    def do_HEAD(self) -> None:
        self.respond(False)

    def respond(self, body: bool) -> None:
        if self.path not in ASSETS:
            self.send_error(404)
            return
        path, mime = ASSETS[self.path]
        try:
            if path.resolve() != path:
                raise ValueError
            data = checked(path).read_bytes()
        except (OSError, ValueError, RuntimeError):
            self.send_error(404)
            return
        if path.name == PLAYLIST:
            try:
                check_playlist(data.decode())
            except ValueError:
                self.send_error(422, "Invalid playlist")
                return
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'unsafe-inline'; worker-src 'self' blob:; media-src 'self' blob:; frame-ancestors 'none'",
        )
        self.end_headers()
        if body:
            self.wfile.write(data)

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        self.log_message(
            "%s %s",
            getattr(self, "path", "")
            if getattr(self, "path", "") in ASSETS
            else "unknown",
            code,
        )


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 8030), Handler) as server:
        print("Open http://127.0.0.1:8030/")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
