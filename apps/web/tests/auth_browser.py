"""Independent real auth sessions, plus optional screenshots and video."""

import os
import secrets
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from playwright.sync_api import Page, expect, sync_playwright

BASE = os.getenv("STREAMX_WEB_URL", "http://127.0.0.1:3000")
API = os.getenv("STREAMX_DOCS_URL")
OUTPUT = os.getenv("STREAMX_AUTH_EVIDENCE")


def run() -> None:
    email = f"viewer-{secrets.token_hex(4)}@example.com"
    password = secrets.token_urlsafe(24)
    out = Path(OUTPUT) if OUTPUT else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        folder = Path(tmp)
        browser = p.chromium.launch(executable_path=shutil.which("chromium"))
        a, b = [
            browser.new_page(viewport={"width": 1440, "height": 900}) for _ in range(2)
        ]
        frames = 0

        def capture(page: Page, name: str, seconds: int = 0) -> None:
            nonlocal frames
            if out is None:
                return
            page.screenshot(path=out / (name + ".png"))
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                start = time.monotonic()
                page.screenshot(path=folder / f"frame-{frames:04}.jpg", quality=87)
                frames += 1
                page.wait_for_timeout(max(0, 200 - (time.monotonic() - start) * 1000))

        def sign_in(page: Page) -> None:
            page.goto(BASE + "/login")
            page.get_by_label("Email address").fill(email)
            page.get_by_label("Password", exact=True).fill(password)
            page.get_by_role("button", name="Sign in", exact=True).click()
            expect(page.get_by_role("heading", name="Profile")).to_be_visible()
            expect(page.get_by_text(email, exact=True)).to_be_visible()

        a.goto(BASE)
        expect(
            a.get_by_role("navigation").get_by_text("Sign in", exact=True)
        ).to_be_visible()
        capture(a, "anonymous-home", 3)
        a.get_by_role("navigation").get_by_text("Bollywood", exact=True).click()
        a.get_by_role("button", name="Action", exact=True).click()
        expect(
            a.get_by_role("region", name="Catalogue results").locator(".card")
        ).to_have_count(1)
        a.get_by_role("navigation").get_by_text("Hollywood", exact=True).click()
        expect(a.get_by_role("heading", name="Hollywood", exact=True)).to_be_visible()
        capture(a, "public-catalogue", 3)
        b.goto(BASE + "/profile")
        expect(b.get_by_text("Sign in to view your profile.")).to_be_visible()
        a.goto(BASE + "/register")
        capture(a, "registration", 4)
        a.get_by_label("Display name").fill("Fictional Viewer")
        a.get_by_label("Email address").fill(email)
        a.get_by_label("Password", exact=True).fill(password)
        a.get_by_label("Confirm password").fill("synthetic-mismatch")
        a.get_by_role("button", name="Register", exact=True).click()
        expect(a.locator(".account-panel").get_by_role("alert")).to_have_text(
            "Passwords do not match."
        )
        capture(a, "safe-validation", 3)
        a.get_by_label("Confirm password").fill(password)
        a.get_by_role("button", name="Register", exact=True).click()
        expect(
            a.get_by_text("Registration request accepted.", exact=False)
        ).to_be_visible()
        capture(a, "registration-accepted", 3)
        a.goto(BASE + "/login")
        capture(a, "login", 3)
        sign_in(a)
        capture(a, "profile", 4)
        a.get_by_label("Display name").fill("StreamX Demo")
        a.get_by_role("button", name="Save display name").click()
        expect(a.get_by_text("Display name updated.")).to_be_visible()
        capture(a, "updated-profile", 3)
        a.reload()
        expect(a.get_by_label("Display name")).to_have_value("StreamX Demo")
        a.goto(BASE)
        expect(
            a.get_by_role("navigation").get_by_text("StreamX Demo · Profile")
        ).to_be_visible()
        capture(a, "authenticated-home", 4)
        sign_in(b)
        a.goto(BASE + "/profile")
        a.get_by_role("button", name="Sign out", exact=True).click()
        expect(a.get_by_text("Sign in to view your profile.")).to_be_visible()
        capture(a, "signed-out", 3)
        b.reload()
        expect(b.get_by_label("Display name")).to_have_value("StreamX Demo")
        sign_in(a)
        b.get_by_role("button", name="Sign out all devices").click()
        expect(b.get_by_text("Sign in to view your profile.")).to_be_visible()
        a.reload()
        expect(a.get_by_text("Sign in to view your profile.")).to_be_visible()
        a.get_by_role("navigation").get_by_text("Hollywood", exact=True).click()
        expect(a.get_by_role("heading", name="Hollywood", exact=True)).to_be_visible()
        capture(a, "catalogue-after-logout", 4)
        mobile = browser.new_page(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        )
        for path in ("login", "register"):
            mobile.goto(BASE + "/" + path)
            assert mobile.evaluate("document.documentElement.scrollWidth") == 390
            capture(mobile, "mobile-" + path)
        sign_in(mobile)
        assert mobile.evaluate("document.documentElement.scrollWidth") == 390
        capture(mobile, "mobile-profile")
        mobile.get_by_role("button", name="Sign out all devices").click()
        expect(mobile.get_by_text("Sign in to view your profile.")).to_be_visible()
        if API and out:
            a.goto(API)
            expect(a.get_by_text("POST /api/v1/auth/login")).to_be_visible()
            a.get_by_text("POST /api/v1/auth/login").click()
            capture(a, "openapi-auth")
        browser.close()
        if out:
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
                    "-c:v",
                    "libx264",
                    "-threads",
                    "3",
                    "-pix_fmt",
                    "yuv420p",
                    "-movflags",
                    "+faststart",
                    str(out.resolve() / "authentication.mp4"),
                ],
                cwd=folder,
                timeout=60,
                check=True,
            )
    print("Authentication browser workflow passed")


if __name__ == "__main__":
    run()
