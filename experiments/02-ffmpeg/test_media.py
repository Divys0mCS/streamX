import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from media import MediaError, command, inspect_media, run, validate

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "source.mp4"


class MediaTests(unittest.TestCase):
    def test_source(self) -> None:
        data = inspect_media(SOURCE)
        self.assertEqual(data["bytes"], SOURCE.stat().st_size)
        self.assertEqual(data["key_seconds"], [0, 2, 4])
        self.assertEqual(data["gop_frames"], [48] * 3)
        self.assertEqual(data["keyframes"], [0, 48, 96])
        self.assertGreater(data["total_bps"], data["video_bps"])

    def test_reports_and_decode(self) -> None:
        report = json.loads((ROOT / "comparison.json").read_text(encoding="utf-8"))
        markdown = (ROOT / "comparison.md").read_text(encoding="utf-8")
        names = {
            "source",
            "1080p-crf23",
            "720p-crf23",
            "480p-crf23",
            "720p-crf18",
            "720p-crf30",
            "720p-800k",
            "720p-2400k",
        }
        self.assertCountEqual([r["name"] for r in report["files"]], names)
        for row in report["files"]:
            name = row["name"]
            with self.subTest(name=name):
                height = 1080 if name == "source" else int(name.split("p")[0])
                info = validate(ROOT / f"{name}.mp4", height)
                for key, value in info.items():
                    self.assertEqual(row[key], value)
                self.assertGreater(row["seconds"], 0)
                self.assertEqual(
                    row["ratio"], round(SOURCE.stat().st_size / info["bytes"], 2)
                )
                self.assertIn(
                    f"| {name} | {info['width']}×{height} | {info['bytes']} |", markdown
                )

    def test_command(self) -> None:
        target = ROOT / "output with spaces.mp4"
        args = command(SOURCE, target, 480, crf=23)
        self.assertEqual(args[-1], str(target))
        self.assertEqual(args[args.index("-crf") + 1], "23")
        self.assertIn("scale=854:480,setsar=1", args)
        self.assertNotIn("-b:v", args)
        args = command(SOURCE, target, 720, kbps=800)
        self.assertEqual(args[args.index("-b:v") + 1], "800k")
        self.assertNotIn("-crf", args)

    def test_bad_settings(self) -> None:
        for height, crf, kbps in [
            (720, None, None),
            (720, 23, 800),
            (720, 52, None),
            (480, None, 0),
            (2160, 18, None),
        ]:
            with self.assertRaises(ValueError):
                command(SOURCE, ROOT / "bad.mp4", height, crf=crf, kbps=kbps)

    def test_wrong_dimensions(self) -> None:
        with self.assertRaisesRegex(MediaError, "width"):
            validate(SOURCE, 720)

    def test_wrong_duration_codec_and_gop(self) -> None:
        data = inspect_media(SOURCE)
        for key, value in [
            ("audio_seconds", 3),
            ("audio", "other"),
            ("video", "other"),
            ("keyframes", [0]),
            ("frames", 143),
        ]:
            with patch("media.inspect_media", return_value={**data, key: value}):
                with self.assertRaisesRegex(MediaError, key):
                    validate(SOURCE, 1080)

    def test_missing_empty_corrupt(self) -> None:
        with TemporaryDirectory() as folder:
            path = Path(folder) / "invalid.mp4"
            for content in (None, b"", b"invalid"):
                if content is not None:
                    path.write_bytes(content)
                with self.assertRaises(MediaError):
                    inspect_media(path)

    def test_invalid_probe_response(self) -> None:
        for raw in ("invalid", "{}"):
            with patch("media.run", return_value=raw):
                with self.assertRaises(MediaError):
                    inspect_media(SOURCE)

    def test_timeout_and_missing_tool(self) -> None:
        for error in (FileNotFoundError(), subprocess.TimeoutExpired("ffmpeg", 90)):
            with patch("media.subprocess.run", side_effect=error):
                with self.assertRaises(MediaError):
                    run(["ffmpeg", "-version"])
