import unittest
from http.client import HTTPConnection
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from pack import OUTPUT, PLAYLIST, SEGMENTS, check_playlist, validate
from serve import ASSETS, Handler
from http.server import ThreadingHTTPServer


class PlaylistTests(unittest.TestCase):
    def test_profile(self) -> None:
        validate(OUTPUT)

    def test_invalid(self) -> None:
        valid = (OUTPUT / PLAYLIST).read_text()
        for old, new in [
            ("TARGETDURATION:2", "TARGETDURATION:1"),
            ("SEQUENCE:0", "SEQUENCE:1"),
            ("2.000000", "1.500000"),
            ("#EXT-X-ENDLIST", ""),
            ("part01.ts", "part00.ts"),
            ("part00.ts", "../part00.ts"),
            ("part02.ts", "https://invalid.example/a.ts"),
            ("#EXT-X-PLAYLIST-TYPE:VOD", ""),
            ("#EXT-X-INDEPENDENT-SEGMENTS", ""),
        ]:
            with self.subTest(field=old), self.assertRaises(ValueError):
                check_playlist(valid.replace(old, new))

    def test_absent_corrupt_or_misaligned(self) -> None:
        with TemporaryDirectory() as temp:
            folder = copytree(OUTPUT, Path(temp) / "media")
            first = folder / SEGMENTS[0]
            first.unlink()
            with self.assertRaises(ValueError):
                validate(folder)
            first.write_bytes(b"bad")
            with self.assertRaises(ValueError):
                validate(folder)
            first.write_bytes((folder / SEGMENTS[1]).read_bytes())
            with self.assertRaises(ValueError):
                validate(folder)


class HttpTests(unittest.TestCase):
    def setUp(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = server.server_port
        thread = Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def request(self, path: str, status: int, method: str = "GET") -> None:
        conn = HTTPConnection("127.0.0.1", self.port, timeout=3)
        self.addCleanup(conn.close)
        conn.request(method, path)
        response = conn.getresponse()
        self.assertEqual(response.status, status)
        body = response.read()
        if status == 200:
            expected = ASSETS[path][0].read_bytes()
            mime = (
                "application/vnd.apple.mpegurl"
                if path.endswith(".m3u8")
                else "video/mp2t"
            )
            self.assertEqual(response.getheader("Content-Type"), mime)
            self.assertEqual(response.getheader("Content-Length"), str(len(expected)))
            self.assertEqual(body, expected if method == "GET" else b"")

    def test_http(self) -> None:
        for name in (PLAYLIST, *SEGMENTS):
            for method in ("GET", "HEAD"):
                self.request("/" + name, 200, method)

    def test_paths(self) -> None:
        for path in (
            "/../serve.py",
            "/%2e%2e/serve.py",
            "/serve.py",
            "/part00.ts?x",
            "/part04.ts",
            "/output/",
        ):
            self.request(path, 404)

    def test_missing_and_invalid(self) -> None:
        with TemporaryDirectory() as temp:
            path = Path(temp) / "broken"
            with patch.dict(ASSETS, {"/part00.ts": (path, "video/mp2t")}):
                self.request("/part00.ts", 404)
            bad = Path(temp) / PLAYLIST
            bad.write_text("#EXTM3U")
            with patch.dict(
                ASSETS, {"/index.m3u8": (bad, "application/vnd.apple.mpegurl")}
            ):
                self.request("/index.m3u8", 422)
