"""Capture a paced silent demonstration from the running local web app."""

import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

base = os.getenv("STREAMX_WEB_URL", "http://127.0.0.1:3000")
output = Path(os.environ["STREAMX_EVIDENCE"]).resolve() / "catalogue-demo.mp4"

with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
    browser = p.chromium.launch(executable_path=shutil.which("chromium"))
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    frame = 0

    def hold(seconds: float) -> None:
        global frame
        stop = time.monotonic() + seconds
        while time.monotonic() < stop:
            started = time.monotonic()
            page.screenshot(path=Path(folder) / f"shot{frame:04}.jpg", quality=89)
            frame += 1
            page.wait_for_timeout(max(0, 200 - (time.monotonic() - started) * 1000))

    def nav(name: str) -> None:
        page.get_by_role("navigation").get_by_text(name, exact=True).click()

    def heading(name: str) -> None:
        expect(page.get_by_role("heading", name=name, exact=True)).to_be_visible()

    page.goto(base)
    heading("The Last Monsoon")
    hold(4)
    nav("Bollywood")
    heading("Bollywood")
    page.get_by_role("heading", name="Browse Bollywood").scroll_into_view_if_needed()
    hold(4)
    page.get_by_role("button", name="Action", exact=True).click()
    expect(page).to_have_url(re.compile("genres=action"))
    hold(3)
    page.get_by_role("button", name="Mystery", exact=True).click()
    expect(page).to_have_url(re.compile("genres=action%2Cmystery"))
    hold(3)
    page.get_by_text("Advanced filters", exact=True).click()
    page.get_by_label("Release year", exact=True).select_option("2025")
    expect(page).to_have_url(re.compile("year=2025"))
    hold(4)
    page.get_by_role("button", name="Clear all").click()
    expect(page).to_have_url(base + "/bollywood")
    hold(3)
    nav("Hollywood")
    heading("Hollywood")
    page.get_by_role("button", name="Science Fiction", exact=True).click()
    expect(page).to_have_url(re.compile("genres=science-fiction"))
    hold(4)
    nav("Search")
    page.get_by_label("Search catalogue").fill("Signal Beyond")
    page.get_by_role("button", name="Search", exact=True).click()
    expect(page.get_by_text("1 title for", exact=False)).to_be_visible()
    hold(4)
    page.get_by_role("link", name=re.compile("Signal Beyond")).click()
    heading("Signal Beyond")
    hold(4)
    page.goto(base + "/diagnostics")
    heading("API reachable")
    hold(4)
    browser.close()
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-framerate",
            "5",
            "-i",
            "shot%04d.jpg",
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
            str(output),
        ],
        cwd=folder,
        check=True,
        timeout=60,
    )
