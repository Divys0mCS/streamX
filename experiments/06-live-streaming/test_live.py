import json
import subprocess
import time
import unittest
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import psutil  # type: ignore[import-untyped]

from lab_server import running
from pipeline import commands, parse


class Profile(unittest.TestCase):
    def test_invalid(self) -> None:
        for args in [(0, 640, 360, 24), (1234, 641, 360, 24), (1234, 640, 360, 0)]:
            with self.assertRaises(ValueError):
                commands(*args)

    def test_args(self) -> None:
        receive, send = commands(12345, 800, 450, 25)
        self.assertEqual(send[send.index("-g") + 1], "50")
        self.assertEqual(receive[receive.index("-i") + 1], send[-1])
        self.assertEqual(send[-1], "rtmp://127.0.0.1:12345/live/pattern")
        self.assertIn("copy", receive)

    def test_parse(self) -> None:
        valid = "#EXTM3U\n#EXT-X-VERSION:6\n#EXT-X-TARGETDURATION:2\n#EXT-X-MEDIA-SEQUENCE:8\n#EXT-X-INDEPENDENT-SEGMENTS\n#EXTINF:2.000000,\npart8.ts\n"
        self.assertEqual(parse(valid), (8, ["part8.ts"]))
        for bad in [
            valid + "#EXT-X-ENDLIST",
            valid.replace("part8", "part9"),
            valid.replace("2.0", "1.0"),
            valid.replace("part8", "../part8"),
        ]:
            with self.assertRaises(ValueError):
                parse(bad)


def decode(data: bytes) -> float:
    args = [
        "-v",
        "error",
        "-protocol_whitelist",
        "pipe",
        "-f",
        "mpegts",
        "-i",
        "pipe:0",
    ]

    def run(cmd: list[str]) -> bytes:
        r = subprocess.run(cmd, input=data, capture_output=True, check=True, timeout=8)
        assert not r.stderr, r.stderr
        return r.stdout

    doc = json.loads(
        run(["ffprobe", *args, "-show_frames", "-show_streams", "-of", "json"])
    )
    v, a = doc["streams"]
    assert (v["codec_name"], a["codec_name"]) == ("h264", "aac")
    assert (v["width"], v["height"]) == (640, 360)
    frames = [f for f in doc["frames"] if f["media_type"] == "video"]
    assert len(frames) == 48 and [
        i for i, f in enumerate(frames) if f["key_frame"]
    ] == [0]
    start = float(frames[0]["pts_time"])
    assert abs(float(frames[-1]["pts_time"]) - start + 1 / 24 - 2) < 0.002
    assert all(
        abs(float(f["pts_time"]) - start - i / 24) < 0.002 for i, f in enumerate(frames)
    )
    run(
        [
            "ffmpeg",
            "-xerror",
            "-err_detect",
            "explode",
            *args,
            "-map",
            "0:v",
            "-map",
            "0:a",
            "-enc_time_base:v",
            "demux",
            "-fps_mode",
            "passthrough",
            "-f",
            "null",
            "-",
        ]
    )
    return start


class Network(unittest.TestCase):
    def setUp(self) -> None:
        self.url, self.server = self.enterContext(running())

    def get(self, path: str, post: bool = False) -> Any:
        req = Request(
            self.url + path,
            headers={"Origin": self.url, "X-Live": "1"},
            method="POST" if post else "GET",
        )
        with urlopen(req, timeout=6) as response:
            return json.load(response)

    def info(self) -> Any:
        return self.get("/diagnostics")

    def wait(self, count: int) -> Any:
        for _ in range(120):
            d = self.info()
            if d["history"] and d["history"][-1]["total"] >= count:
                return d
            time.sleep(0.2)
        self.fail(self.info())

    def test_safe(self) -> None:
        for path in [
            "/pipeline.py",
            "/../requirements.txt",
            "/media/invalid/part0.ts",
            "/%2e%2e/live.js",
        ]:
            with self.assertRaises(HTTPError) as e:
                self.get(path)
            self.assertEqual(e.exception.code, 404)
        with self.assertRaises(HTTPError) as e:
            urlopen(Request(self.url + "/control/start", method="POST"), timeout=2)
        self.assertEqual(e.exception.code, 403)
        self.assertEqual(self.get("/health")["state"], "offline")

    def test_rolling(self) -> None:
        d = self.get("/control/start", True)
        base = "/media/" + d["session"] + "/"
        with self.assertRaises(HTTPError) as e:
            self.get(base + "live.m3u8")
        self.assertEqual(e.exception.code, 503)

        def read(name: str) -> bytes:
            with urlopen(self.url + base + name, timeout=4) as r:
                self.assertEqual(r.headers["Cache-Control"], "no-store")
                self.assertEqual(
                    r.headers.get_content_type(),
                    "video/mp2t"
                    if name.endswith(".ts")
                    else "application/vnd.apple.mpegurl",
                )
                return bytes(r.read())

        self.wait(1)
        self.assertEqual(parse(read("live.m3u8").decode())[0], 0)
        self.wait(7)
        seq, names = parse(read("live.m3u8").decode())
        self.assertEqual((seq, len(names)), (1, 6))
        first = read("part0.ts")
        blobs = [read(n) for n in names]
        pts = list(map(decode, [first, *blobs]))
        print("Independent keyframes", pts)
        self.assertTrue(all(abs(b - a - 2) < 0.002 for a, b in zip(pts, pts[1:])))
        latest = self.wait(10)
        self.assertLessEqual(latest["retained"], 10)
        with self.assertRaises(HTTPError) as e:
            read("part0.ts")
        self.assertEqual(e.exception.code, 410)
        self.assertEqual(self.get("/health")["state"], "online")
        fresh = self.get("/control/restart", True)
        self.assertNotEqual(fresh["session"], d["session"])
        with self.assertRaises(HTTPError) as e:
            read("live.m3u8")
        self.assertEqual(e.exception.code, 410)
        self.wait(1)
        self.get("/control/stop", True)
        self.assertTrue(
            all(w["exit"] is not None for w in self.info()["workers"].values())
        )


def test_shutdown() -> None:
    with running() as (url, _):
        with urlopen(
            Request(
                url + "/control/start",
                headers={"Origin": url, "X-Live": "1"},
                method="POST",
            ),
            timeout=6,
        ):
            pass
        time.sleep(1)
        with urlopen(url + "/diagnostics", timeout=3) as r:
            workers = json.load(r)["workers"]
    assert len(workers) == 2 and all(
        not psutil.pid_exists(w["pid"]) for w in workers.values()
    )


class Shutdown(unittest.TestCase):
    def test_shutdown(self) -> None:
        test_shutdown()
