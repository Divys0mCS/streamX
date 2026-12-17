"""Real local and remote MP4 playback with redacted HTTP and timing evidence."""

import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Page, Response, expect, sync_playwright

WEB = os.getenv("STREAMX_WEB_URL", "http://127.0.0.1:3000")
API = os.getenv("STREAMX_PLAYBACK_API", "http://127.0.0.1:8100")
OUTPUT = os.getenv("STREAMX_MEDIA_EVIDENCE")


def run() -> None:
    out = Path(OUTPUT).resolve() if OUTPUT else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp, sync_playwright() as p:
        folder = Path(temp)
        browser = p.chromium.launch(executable_path=shutil.which("chromium"))
        a, b = [
            browser.new_page(viewport={"width": 1440, "height": 900}) for _ in range(2)
        ]
        mobile = browser.new_page(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        )
        rows: list[dict[str, object]] = []
        timings: dict[str, float] = {}
        frames = 0

        def track(response: Response) -> None:
            url = urlsplit(response.url)
            if (url.port == 8175 and url.path == "/signal-demo.mp4") or (
                url.path.startswith("/playback-api/") and url.path.endswith("/media")
            ):
                rows.append(
                    {
                        "route": "independent demo origin"
                        if url.port == 8175
                        else "same-origin protected MP4",
                        "status": response.status,
                        "range": response.request.header_value("range"),
                        "content_range": response.header_value("content-range"),
                        "content_length": response.header_value("content-length"),
                    }
                )

        for page in (a, b, mobile):
            page.on("response", track)

        def capture(page: Page, name: str, seconds: int = 0) -> None:
            nonlocal frames
            if not out:
                return
            page.screenshot(path=out / (name + ".png"))
            viewport = page.viewport_size
            for _ in range(seconds * 5):
                start = time.monotonic()
                if viewport == {"width": 1440, "height": 900}:
                    page.screenshot(path=folder / f"frame-{frames:04}.jpg", quality=88)
                    frames += 1
                page.wait_for_timeout(max(0, 200 - (time.monotonic() - start) * 1000))

        def account(page: Page) -> tuple[str, str]:
            email = "viewer-" + secrets.token_hex(5) + "@example.com"
            password = secrets.token_urlsafe(24)
            page.goto(WEB + "/register")
            page.get_by_label("Display name").fill("Synthetic Viewer")
            page.get_by_label("Email address").fill(email)
            page.get_by_label("Password", exact=True).fill(password)
            page.get_by_label("Confirm password").fill(password)
            page.get_by_role("button", name="Register", exact=True).click()
            expect(
                page.get_by_text("Registration request accepted.", exact=False)
            ).to_be_visible()
            return email, password

        def sign_in(
            page: Page, credentials: tuple[str, str], target: str = "/profile"
        ) -> None:
            page.goto(
                WEB + "/login" + ("?next=" + target if target != "/profile" else "")
            )
            page.get_by_label("Email address").fill(credentials[0])
            page.get_by_label("Password", exact=True).fill(credentials[1])
            page.get_by_role("button", name="Sign in", exact=True).click()
            expect(page).to_have_url(WEB + target)

        def start(page: Page, label: str) -> str:
            started = time.monotonic()
            page.get_by_role("button", name="Start playback", exact=True).click()
            video = page.locator("video")
            start_over = page.get_by_role("button", name="Start Over", exact=True)
            expect(video.or_(start_over)).to_be_visible()
            if start_over.is_visible():
                start_over.click()
            expect(video).to_be_visible()
            page.wait_for_function(
                "document.querySelector('video')?.readyState>=2", timeout=12000
            )
            video.evaluate("(v)=>v.play()")
            page.wait_for_function(
                "document.querySelector('video')?.currentTime>.1", timeout=12000
            )
            timings[label] = round((time.monotonic() - started) * 1000, 1)
            reference = video.get_attribute("src")
            assert reference
            return reference

        a.goto(WEB)
        expect(a.get_by_role("heading", name="The Last Monsoon")).to_be_visible()
        capture(a, "home", 4)
        a.get_by_role("navigation").get_by_text("Bollywood", exact=True).click()
        a.get_by_role("button", name="Mystery", exact=True).click()
        expect(
            a.get_by_role("region", name="Catalogue results").locator(".card")
        ).to_have_count(2)
        a.get_by_role("region", name="Catalogue results").get_by_role(
            "link", name="The Last Monsoon", exact=False
        ).click()
        expect(a.get_by_role("link", name="Play title")).to_be_visible()
        capture(a, "bollywood-title", 4)
        a.get_by_role("link", name="Play title").click()
        expect(a).to_have_url(re.compile(r"/watch/[a-f0-9-]{36}$"))
        watch = urlsplit(a.url).path
        a.get_by_role("button", name="Start playback").click()
        expect(a.get_by_text("Sign in to play.", exact=False)).to_be_visible()
        user = account(a)
        sign_in(a, user, watch)
        local = start(a, "local_start_ms")
        assert local.startswith("/playback-api/")
        capture(a, "local-player", 7)
        video = a.locator("video")
        video.evaluate("(v)=>v.pause()")
        assert video.evaluate("(v)=>v.paused")
        capture(a, "paused", 3)
        seek = time.monotonic()
        video.evaluate("(v)=>{v.volume=.35;v.currentTime=12}")
        a.wait_for_function(
            "(()=>{const v=document.querySelector('video');return !v.seeking && v.currentTime>=11.9 && v.readyState>=2})()",
            timeout=12000,
        )
        timings["local_seek_ms"] = round((time.monotonic() - seek) * 1000, 1)
        video.evaluate("(v)=>v.play()")
        assert (
            a.request.get(WEB + local, headers={"Range": "bytes=12-43"}).status == 206
        )
        capture(a, "seek-and-resume", 5)
        assert b.request.get(WEB + local).status == 401
        sign_in(b, account(b))
        assert b.request.get(WEB + local).status == 404
        a.get_by_role("button", name="End playback session").click()
        expect(a.get_by_text("Playback session ended.")).to_be_visible()
        assert a.request.head(WEB + local).status == 404

        a.goto(WEB + "/movies/signal-beyond")
        capture(a, "hollywood-title", 4)
        a.get_by_role("link", name="Play title").click()
        remote = start(a, "remote_start_ms")
        assert remote == "http://127.0.0.1:8175/signal-demo.mp4"
        assert a.locator("video").get_attribute("crossorigin") == "anonymous"
        capture(a, "remote-player", 7)
        a.get_by_role("button", name="End playback session").click()
        a.goto(WEB + "/series/the-ledger-room")
        a.get_by_role("link", name="Play episode 1").click()
        start(a, "episode_start_ms")
        capture(a, "episode-player", 6)
        a.goto(WEB + "/tv-shows/sunday-table")
        a.get_by_role("link", name="Play episode 1").click()
        start(a, "tv_start_ms")
        capture(a, "tv-episode-player", 4)

        sign_in(mobile, user, watch)
        assert mobile.evaluate("document.documentElement.scrollWidth") == 390
        start(mobile, "mobile_start_ms")
        capture(mobile, "mobile-player")
        a.goto(WEB + "/movies/paper-kingdom")
        expect(a.get_by_text("Playback unavailable", exact=False)).to_be_visible()
        capture(a, "unavailable-title", 3)
        # Revoke a genuine playback token then reload its real protected
        # video URL. The media element reports the actual rejected fetch.
        a.goto(WEB + watch)
        revoked = start(a, "error_setup_start_ms")
        status = a.evaluate(
            r"""async media=>{
          const {token}=await (await fetch('/account-api/csrf')).json();
          return (await fetch(media.replace(/\/media$/, ''),{method:'DELETE',headers:{'X-CSRF-Token':token}})).status;
        }""",
            revoked,
        )
        assert status == 204
        assert a.request.head(WEB + revoked).status == 404
        expect(
            a.get_by_text("Playback session is no longer available.", exact=True)
        ).to_be_visible(timeout=20000)
        capture(a, "playback-error", 3)
        assert any(
            r["status"] == 206 and r["route"] == "independent demo origin" for r in rows
        )
        assert any(
            r["status"] == 206 and r["route"] == "same-origin protected MP4"
            for r in rows
        )
        # Advance the browser clock past the real descriptor's 20-minute cap.
        # PostgreSQL expiration and protected requests are checked separately
        # by the API integration tests using a genuinely expired session.
        a.goto(WEB + watch)
        a.clock.install()
        start(a, "expiry_setup_start_ms")
        a.clock.fast_forward("21:00")
        expect(
            a.get_by_text("Playback session expired. Start playback again.")
        ).to_be_visible()
        expect(a.locator("video")).to_have_count(0)
        if out:
            a.goto(API + "/docs")
            expect(
                a.get_by_text("POST /api/v1/playback/sessions", exact=True)
            ).to_be_visible()
            a.get_by_text("POST /api/v1/playback/sessions", exact=True).click()
            capture(a, "api-docs")
            (out / "network.json").write_text(
                json.dumps({"requests": rows, "timings_ms": timings}, indent=2),
                encoding="utf-8",
            )
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-y",
                    "-framerate",
                    "5",
                    "-i",
                    "frame-%04d.jpg",
                    "-vf",
                    "fps=25",
                    "-threads",
                    "3",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    str(out / "playback.mp4"),
                ],
                cwd=folder,
                check=True,
                timeout=60,
            )
        print("Playback browser passed:", timings)
        browser.close()


if __name__ == "__main__":
    run()
