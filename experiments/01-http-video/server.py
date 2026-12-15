"""Loopback-only progressive MP4 experiment."""

import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAX_BYTES = 4 * 1024 * 1024


def byte_range(value: str, size: int) -> tuple[int, int]:
    """Return inclusive offsets for one range or reject it."""
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", value, re.I)
    if not match:
        raise ValueError
    first, last = match.groups()
    if first:
        start = int(first)
        end = min(int(last), size - 1) if last else size - 1
    elif last:
        start = max(size - int(last), 0)
        end = size - 1
    else:
        raise ValueError
    if start > end:
        raise ValueError
    return start, end


class Player(BaseHTTPRequestHandler):
    timeout = 5

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        # Avoid logging arbitrary request paths or query strings.
        self.log_message("response %s", code)

    def do_HEAD(self) -> None:
        self.serve(body=False)

    def do_GET(self) -> None:
        self.serve(body=True)

    def serve(self, body: bool) -> None:
        if self.path == "/":
            file, mime = ROOT / "index.html", "text/html; charset=utf-8"
        elif self.path == "/clip.mp4":
            file, mime = ROOT / "clip.mp4", "video/mp4"
        else:
            self.send_error(404)
            return

        try:
            if file.is_symlink() or not file.is_file():
                raise FileNotFoundError
            with file.open("rb") as stream:
                data = stream.read(MAX_BYTES + 1)
        except OSError:
            self.send_error(404, "Lab file unavailable")
            return

        size = len(data)
        if not 0 < size <= MAX_BYTES:
            self.send_error(500, "Lab file empty or too large")
            return

        status = 200
        content_range = None
        ranges = self.headers.get_all("Range", [])
        if body and mime == "video/mp4" and ranges:
            try:
                if len(ranges) != 1:
                    raise ValueError
                start, end = byte_range(ranges[0], size)
            except ValueError:
                status = 416
                content_range = f"bytes */{size}"
                data = b""
            else:
                status = 206
                content_range = f"bytes {start}-{end}/{size}"
                data = data[start : end + 1]

        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        if mime == "video/mp4":
            self.send_header("Accept-Ranges", "bytes")
        if content_range:
            self.send_header("Content-Range", content_range)
        self.end_headers()
        if body:
            self.wfile.write(data)


if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 8000), Player) as server:
        print("Open http://127.0.0.1:8000/")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
