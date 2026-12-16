"""Exercise the running application with Chromium and optionally save evidence."""

import os
import re
import shutil
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = os.getenv("STREAMX_WEB_URL", "http://127.0.0.1:3000")
ARTIFACT = os.getenv("STREAMX_EVIDENCE")
out = Path(ARTIFACT) if ARTIFACT else None


def test_browser() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(viewport={"width": 1440, "height": 980})
        page.set_default_timeout(8000)

        def visit(path: str) -> None:
            response = page.goto(BASE + path)
            assert response and response.ok

        def capture(name: str, target=page) -> None:
            if out:
                out.mkdir(parents=True, exist_ok=True)
                target.locator("img").evaluate_all(
                    "images => Promise.race([Promise.allSettled(images.filter(i=>i.getBoundingClientRect().top<innerHeight).map(i=>i.decode())), new Promise(resolve=>setTimeout(resolve,2000))])"
                )
                target.screenshot(path=out / f"{name}.png")

        visit("/")
        expect(page.get_by_role("heading", name="The Last Monsoon")).to_be_visible()
        capture("desktop-home")
        page.get_by_role("navigation").get_by_text("Bollywood", exact=True).click()
        expect(
            page.get_by_role("heading", name="Bollywood", exact=True)
        ).to_be_visible()
        capture("bollywood")
        results = page.get_by_role("region", name="Catalogue results")
        expect(results.locator(".card")).to_have_count(4)
        page.get_by_role("button", name="Action", exact=True).click()
        expect(results.locator(".card")).to_have_count(1)
        page.get_by_role("button", name="Mystery", exact=True).click()
        expect(results.locator(".card")).to_have_count(3)
        expect(page).to_have_url(re.compile("genres=action%2Cmystery"))
        capture("genres")
        page.get_by_text("Advanced filters", exact=True).click()
        page.get_by_label("Release year", exact=True).select_option("2025")
        expect(results.locator(".card")).to_have_count(2)
        capture("advanced-filters")
        page.get_by_label("Sort by").select_option("az")
        expect(page).to_have_url(re.compile("sort=az"))
        expect(results.locator(".card").first).to_contain_text("Crimson Metro")
        page.reload()
        expect(results.locator(".card")).to_have_count(2)
        capture("filtered-results")
        # App Router history remains usable across query-only transitions.
        page.go_back()
        expect(page).not_to_have_url(re.compile("sort=az"))
        page.go_forward()
        expect(page).to_have_url(re.compile("sort=az"))
        page.get_by_role("button", name="Clear all").click()
        expect(results.locator(".card")).to_have_count(4)
        expect(results).not_to_contain_text("Signal Beyond")
        visit("/hollywood")
        capture("hollywood")
        expect(results.locator(".card")).to_have_count(4)
        page.get_by_role("button", name="Science Fiction", exact=True).click()
        expect(results.locator(".card")).to_have_count(2)
        page.get_by_text("Advanced filters", exact=True).click()
        page.get_by_label("Original language").select_option("hindi")
        expect(results.get_by_text("No matching titles")).to_be_visible()
        page.get_by_role("button", name="Clear all").click()
        expect(results.locator(".card")).to_have_count(4)
        visit("/search")
        page.get_by_label("Search catalogue").fill("Signal Beyond")
        page.get_by_role("button", name="Search", exact=True).click()
        expect(results.locator(".card")).to_have_count(1)
        capture("search-results")
        results.get_by_role("link", name=re.compile("Signal Beyond")).click()
        expect(page.get_by_role("heading", name="Signal Beyond")).to_be_visible()
        expect(
            page.get_by_text("Available audio English, Hindi", exact=False)
        ).to_be_visible()
        capture("movie-detail")
        visit("/series")
        capture("web-series")
        page.get_by_role("link", name=re.compile("The Ledger Room")).click()
        expect(page.get_by_role("heading", name="Season 1")).to_be_visible()
        visit("/tv-shows")
        capture("tv-shows")
        visit("/diagnostics")
        expect(page.get_by_role("heading", name="API reachable")).to_be_visible()
        assert re.fullmatch(r"[0-9a-f]{32}", page.locator("code").inner_text())
        capture("diagnostics")
        mobile = browser.new_page(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        )
        mobile.goto(BASE)
        expect(
            mobile.get_by_role("navigation").get_by_text("Hollywood", exact=True)
        ).to_be_visible()
        assert mobile.evaluate("document.documentElement.scrollWidth") == 390
        capture("mobile-home", mobile)
        mobile.get_by_role("navigation").get_by_text("TV Shows", exact=True).click()
        expect(
            mobile.get_by_role("heading", name="TV shows", exact=True)
        ).to_be_visible()
        if out:
            page.goto(os.getenv("STREAMX_DOCS_URL", "http://127.0.0.1:8100/docs"))
            expect(page.get_by_role("heading", name="streamX API")).to_be_visible()
            capture("openapi")
        browser.close()


if __name__ == "__main__":
    test_browser()
