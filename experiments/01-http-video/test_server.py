import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch

from server import ROOT, Player


class PlaybackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clip = (ROOT / "clip.mp4").read_bytes()
        self.size = len(self.clip)
        self.assertGreater(self.size, 100)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Player)
        self.port = server.server_port
        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def request(
        self,
        status: int,
        span: str | None = None,
        method: str = "GET",
        path: str = "/clip.mp4",
        expected: bytes = b"",
        interval: str | None = None,
    ) -> bytes:
        conn = HTTPConnection("127.0.0.1", self.port, timeout=3)
        self.addCleanup(conn.close)
        headers = {"Range": span} if span else {}
        conn.request(method, path, headers=headers)
        response = conn.getresponse()
        data = response.read()
        self.assertEqual(response.status, status)
        if path == "/clip.mp4" and status != 404:
            self.assertEqual(response.getheader("Content-Type"), "video/mp4")
            self.assertEqual(response.getheader("Accept-Ranges"), "bytes")
            self.assertEqual(response.getheader("Content-Range"), interval)
            length = self.size if method == "HEAD" else len(expected)
            self.assertEqual(response.getheader("Content-Length"), str(length))
            self.assertEqual(data, expected)
        return data

    def test_player(self) -> None:
        self.assertIn(b'src="/clip.mp4"', self.request(200, path="/"))

    def test_full(self) -> None:
        self.request(200, expected=self.clip)

    def test_head(self) -> None:
        self.request(200, method="HEAD")
        self.request(200, "bytes=1-2", method="HEAD")

    def test_ranges(self) -> None:
        n = self.size
        for span, start, stop in [
            ("0-0", 0, 1),
            ("8-31", 8, 32),
            ("20-", 20, n),
            ("-8", n - 8, n),
            (f"{n - 2}-{n + 1}", n - 2, n),
            (f"-{n + 1}", 0, n),
        ]:
            with self.subTest(span=span):
                self.request(
                    206,
                    "bytes=" + span,
                    expected=self.clip[start:stop],
                    interval=f"bytes {start}-{stop - 1}/{n}",
                )

    def test_invalid_ranges(self) -> None:
        for span in [
            f"{self.size}-",
            "5-2",
            "-0",
            "-",
            "a-b",
            "0-2,5-6",
            "9" * 5000 + "-",
        ]:
            with self.subTest(span=span):
                self.request(416, "bytes=" + span, interval=f"bytes */{self.size}")

    def test_fixed_paths(self) -> None:
        for path in ["/../README.md", "/%2e%2e/README.md", "/server.py", "/clip.mp4/x"]:
            self.request(404, path=path)

    def test_missing_clip(self) -> None:
        with patch("server.ROOT", ROOT / "absent"):
            self.request(404)
