"""Verify real persistent discovery against local services and an optional probe DB."""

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

import psycopg
from playwright.sync_api import Page, Response, expect, sync_playwright

WEB = os.getenv("STREAMX_WEB_URL", "http://127.0.0.1:3000")
API = os.getenv("STREAMX_CATALOGUE_API", "http://127.0.0.1:8100")
OUTPUT = os.getenv("STREAMX_CATALOGUE_EVIDENCE")
PROBE = os.getenv("STREAMX_CATALOGUE_PROBE_URL")


def main() -> None:
    output = Path(OUTPUT).resolve() if OUTPUT else None
    if output:
        output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as playwright:
        folder = Path(tmp)
        browser = playwright.chromium.launch(executable_path=shutil.which("chromium"))
        desktop = browser.new_page(viewport={"width": 1440, "height": 950})
        mobile = browser.new_page(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        )
        frames = 0
        requests: list[dict[str, str | int]] = []
        mobile_routes: list[tuple[str, str, str]] = []

        def observe(response: Response) -> None:
            url = urlsplit(response.url)
            if response.request.resource_type not in (
                "fetch",
                "document",
            ) or url.path.startswith("/account-api/"):
                return
            requests.append(
                {
                    "url": url.path + ("?" + url.query if url.query else ""),
                    "status": response.status,
                    "type": response.request.resource_type,
                }
            )

        desktop.on("response", observe)

        def capture(page: Page, name: str, seconds: int = 0) -> None:
            nonlocal frames
            if not output:
                return
            page.screenshot(path=output / f"{name}.png", timeout=10000)
            if (
                page == desktop
                and name not in {"authenticated-catalogue", "database-probe"}
                and urlsplit(page.url).netloc == urlsplit(WEB).netloc
            ):
                region = (
                    "Catalogue results"
                    if name
                    in ("genre-filters", "advanced-filters", "pagination", "search")
                    else ""
                )
                mobile_routes.append((name, page.url, region))
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                start = time.monotonic()
                page.screenshot(path=folder / f"frame-{frames:04}.jpg", quality=87)
                frames += 1
                page.wait_for_timeout(max(0, 200 - (time.monotonic() - start) * 1000))

        def open_page(path: str, heading: str) -> None:
            result = desktop.goto(WEB + path)
            assert result and result.ok
            expect(
                desktop.get_by_role("heading", name=heading, exact=True)
            ).to_be_visible()

        def nav(label: str) -> None:
            desktop.get_by_role("navigation").get_by_text(label, exact=True).click()

        def api(path: str) -> dict:
            response = desktop.request.get(API + "/api/v1/catalogue/" + path)
            requests.append(
                {
                    "url": "/api/v1/catalogue/" + path,
                    "status": response.status,
                    "type": "Playwright direct API check",
                    "request_id": response.headers.get("x-request-id", ""),
                }
            )
            assert response.ok
            return dict(response.json())

        open_page("/", "The Last Monsoon")
        capture(desktop, "home", 4)
        nav("Bollywood")
        region = desktop.get_by_role("region", name="Catalogue results")
        cards = region.locator(".card")
        expect(cards).to_have_count(4)
        capture(desktop, "bollywood", 3)
        desktop.get_by_role("button", name="Action", exact=True).click()
        expect(cards).to_have_count(1)
        desktop.get_by_role("button", name="Mystery", exact=True).click()
        expect(cards).to_have_count(3)
        expect(desktop).to_have_url(re.compile("genres=action%2Cmystery"))
        region.scroll_into_view_if_needed()
        capture(desktop, "genre-filters", 4)
        desktop.get_by_text("Advanced filters", exact=True).click()
        desktop.get_by_label("Release year", exact=True).select_option("2025")
        expect(cards).to_have_count(2)
        desktop.get_by_label("Original language").select_option("hindi")
        expect(desktop).to_have_url(re.compile("language=hindi"))
        actual = api(
            "titles?industry=bollywood&type=movie&genres=action,mystery&year=2025&language=hindi"
        )
        assert actual["total"] == 2
        capture(desktop, "advanced-filters", 4)
        desktop.reload()
        expect(cards).to_have_count(2)
        desktop.go_back()
        expect(desktop).not_to_have_url(re.compile("language=hindi"))
        desktop.go_forward()
        expect(desktop).to_have_url(re.compile("language=hindi"))
        desktop.get_by_role("button", name="Clear all").click()
        expect(cards).to_have_count(4)
        expect(region).not_to_contain_text("Signal Beyond")
        capture(desktop, "bollywood-reset", 3)
        nav("Hollywood")
        expect(cards).to_have_count(4)
        expect(region).not_to_contain_text("Crimson Metro")
        capture(desktop, "hollywood", 3)
        desktop.get_by_label("Sort by").select_option("az")
        expect(cards.first).to_contain_text("Ember Line")
        desktop.get_by_label("Page size").select_option("2")
        expect(cards).to_have_count(2)
        desktop.get_by_role("link", name="Next page").click()
        expect(desktop.get_by_text("Page 2 of 2")).to_be_visible()
        expect(cards).to_have_count(2)
        expect(cards.last).to_contain_text("Signal Beyond")
        region.scroll_into_view_if_needed()
        capture(desktop, "pagination", 4)
        nav("Search")
        desktop.get_by_label("Search catalogue").fill("Signal Beyond")
        desktop.get_by_role("button", name="Search", exact=True).click()
        expect(cards).to_have_count(1)
        assert api("search?q=Signal+Beyond")["items"][0]["slug"] == "signal-beyond"
        capture(desktop, "search", 4)
        region.get_by_role("link", name=re.compile("Signal Beyond")).click()
        expect(desktop.get_by_role("heading", name="Signal Beyond")).to_be_visible()
        expect(
            desktop.get_by_text("Declared audio English, Hindi", exact=False)
        ).to_be_visible()
        capture(desktop, "movie-detail", 4)
        if PROBE:
            validate = urlsplit(PROBE)
            if (
                validate.hostname not in {"127.0.0.1", "localhost"}
                or validate.path != "/streamx_p14_browser"
            ):
                raise ValueError(
                    "Use the dedicated loopback browser database for the metadata probe"
                )
            with psycopg.connect(PROBE, autocommit=True) as connection:
                original = connection.execute(
                    "SELECT name FROM titles WHERE slug = %s", ("signal-beyond",)
                ).fetchone()
                assert original
                try:
                    connection.execute(
                        "UPDATE titles SET name = %s WHERE slug = %s",
                        ("Signal Beyond · Database probe", "signal-beyond"),
                    )
                    desktop.reload()
                    expect(
                        desktop.get_by_role(
                            "heading", name="Signal Beyond · Database probe"
                        )
                    ).to_be_visible()
                    assert (
                        api("titles/signal-beyond")["title"]
                        == "Signal Beyond · Database probe"
                    )
                    capture(desktop, "database-probe", 4)
                finally:
                    connection.execute(
                        "UPDATE titles SET name = %s WHERE slug = %s",
                        (original[0], "signal-beyond"),
                    )
            desktop.reload()
            expect(
                desktop.get_by_role("heading", name="Signal Beyond", exact=True)
            ).to_be_visible()
        open_page("/series", "Web series")
        capture(desktop, "web-series", 2)
        desktop.get_by_role("link", name=re.compile("The Ledger Room")).click()
        expect(desktop.get_by_text("Episode 1 · Pilot")).to_be_visible()
        desktop.get_by_role(
            "heading", name="Seasons and episodes"
        ).scroll_into_view_if_needed()
        capture(desktop, "series-episodes", 4)
        open_page("/tv-shows", "TV shows")
        capture(desktop, "tv-shows", 2)

        email = f"catalogue-{secrets.token_hex(4)}@example.com"
        password = secrets.token_urlsafe(24)
        open_page("/register", "Create an account")
        desktop.get_by_label("Display name").fill("Catalogue Reviewer")
        desktop.get_by_label("Email address").fill(email)
        desktop.get_by_label("Password", exact=True).fill(password)
        desktop.get_by_label("Confirm password").fill(password)
        desktop.get_by_role("button", name="Register", exact=True).click()
        expect(
            desktop.get_by_text("Registration request accepted.", exact=False)
        ).to_be_visible()
        open_page("/login", "Sign in")
        desktop.get_by_label("Email address").fill(email)
        desktop.get_by_label("Password", exact=True).fill(password)
        desktop.get_by_role("button", name="Sign in", exact=True).click()
        expect(desktop.get_by_text(email, exact=True)).to_be_visible()
        nav("Hollywood")
        expect(
            desktop.get_by_role("navigation").get_by_text(
                "Catalogue Reviewer · Profile"
            )
        ).to_be_visible()
        expect(cards).to_have_count(4)
        capture(desktop, "authenticated-catalogue", 3)
        mobile.goto(WEB + "/login")
        mobile.get_by_label("Email address").fill(email)
        mobile.get_by_label("Password", exact=True).fill(password)
        mobile.get_by_role("button", name="Sign in", exact=True).click()
        expect(mobile.get_by_text(email, exact=True)).to_be_visible()
        mobile.goto(WEB + "/hollywood")
        expect(
            mobile.get_by_role("navigation").get_by_text("Catalogue Reviewer · Profile")
        ).to_be_visible()
        capture(mobile, "mobile-authenticated-catalogue")
        desktop.goto(WEB + "/profile")
        desktop.get_by_role("button", name="Sign out", exact=True).click()
        expect(desktop.get_by_text("Sign in to view your profile.")).to_be_visible()

        mobile.goto(WEB + "/bollywood")
        assert mobile.evaluate("document.documentElement.scrollWidth") == 390
        mobile.get_by_text("Advanced filters", exact=True).click()
        mobile.get_by_label("Release year", exact=True).select_option("2025")
        expect(
            mobile.get_by_role("region", name="Catalogue results").locator(".card")
        ).to_have_count(2)
        mobile.get_by_text("Advanced filters", exact=True).scroll_into_view_if_needed()
        capture(mobile, "mobile-filter-controls")
        for name, url, region_name in mobile_routes:
            mobile.goto(url)
            assert mobile.evaluate("document.documentElement.scrollWidth") == 390
            if region_name:
                mobile.get_by_role(
                    "region", name=region_name
                ).scroll_into_view_if_needed()
            capture(mobile, f"mobile-{name}")
        if output:
            desktop.goto(API + "/docs")
            expect(
                desktop.get_by_text("GET /api/v1/catalogue/titles", exact=True)
            ).to_be_visible()
            desktop.get_by_text("GET /api/v1/catalogue/titles", exact=True).click()
            capture(desktop, "api-docs")
            mobile.goto(API + "/docs")
            capture(mobile, "mobile-api-docs")
            (output / "network.json").write_text(
                json.dumps(requests, indent=2), encoding="utf-8"
            )
        browser.close()
        if output:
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
                    str(output / "catalogue.mp4"),
                ],
                cwd=folder,
                timeout=60,
                check=True,
            )
    print("Persistent catalogue browser workflow passed")


if __name__ == "__main__":
    main()
