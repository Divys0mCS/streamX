"""Chromium workflow using real playback samples and private library routes."""

import shutil

import os
from pathlib import Path

from hls_browser import WEB, WATCH, account, sign_in
from playwright.sync_api import Page, expect, sync_playwright


def start(page: Page, path: str, button: str, resume: bool = False) -> None:
    page.goto(WEB + path)
    page.get_by_role("link", name=button).first.click()
    expect(page).to_have_url(WATCH)
    page.get_by_role("button", name="Start playback").click()
    if resume:
        page.get_by_role("button", name="Resume", exact=True).click()
    video = page.locator("video")
    expect(video).to_be_visible()
    page.wait_for_function("document.querySelector('video')?.readyState >= 2")
    video.evaluate("(v)=>v.play()")
    page.wait_for_function("document.querySelector('video')?.currentTime > 0.1")


def save_at(page: Page, seconds: int, status: int = 200) -> None:
    page.locator("video").evaluate("(v, t)=>{v.currentTime=t;}", seconds)
    page.wait_for_function(
        "t=>{const v=document.querySelector('video');return !v.seeking&&v.currentTime>=t}",
        arg=seconds,
    )
    page.locator("video").evaluate("(v)=>v.pause()")
    if status == 409:
        expect(
            page.get_by_text("History changed on another device.", exact=False)
        ).to_be_visible()
        return
    page.wait_for_function(
        """async set=>{const resource=performance.getEntriesByType('resource').find(
            r=>r.name.includes('/progress')&&r.name.includes('/playback-api/'));
            if(!resource)return false;
            const response=await fetch(resource.name,{cache:'no-store'});
            if(!response.ok)return false;
            const state=await response.json();
            return Math.abs(state.position_ms-set*1000)<700;}""",
        arg=seconds,
        polling=200,
        timeout=8000,
    )


def run() -> None:
    folder = os.getenv("STREAMX_LIBRARY_EVIDENCE")
    output = Path(folder) if folder else None
    if output:
        output.mkdir(parents=True, exist_ok=True)

    def screenshot(page: Page, name: str) -> None:
        if output:
            page.screenshot(path=output / name)

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=shutil.which("chromium"))
        desktop = browser.new_page(viewport={"width": 1440, "height": 900})
        mobile = browser.new_page(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        )
        stranger = browser.new_page()
        movie = "/movies/the-last-monsoon"
        episode = "/tv-shows/sunday-table"
        stranger.goto(WEB + movie)
        expect(
            stranger.get_by_role("link", name="Sign in to save this title")
        ).to_be_visible()
        viewer = account(desktop)
        sign_in(desktop, viewer)
        desktop.goto(WEB + movie)
        desktop.get_by_role("button", name="Add to watchlist").click()
        expect(
            desktop.get_by_role("button", name="Remove from watchlist")
        ).to_be_visible()
        desktop.goto(WEB + "/watchlist")
        expect(desktop.get_by_role("link", name="The Last Monsoon")).to_be_visible()
        screenshot(desktop, "watchlist.png")

        start(desktop, movie, "Play title")
        expect(desktop.get_by_text("Protected local HLS")).to_be_visible()
        save_at(desktop, 8)
        sign_in(mobile, viewer)
        start(mobile, movie, "Play title", resume=True)
        assert mobile.locator("video").evaluate("(v)=>v.currentTime") >= 7.9
        save_at(mobile, 12)
        save_at(desktop, 9, status=409)
        desktop.goto(WEB)
        resume = desktop.get_by_role("region", name="Continue Watching")
        expect(resume.get_by_role("link", name="Resume")).to_be_visible()
        resume.scroll_into_view_if_needed()
        screenshot(desktop, "continue-watching.png")

        start(mobile, episode, "Play episode")
        expect(mobile.get_by_text("Protected local MP4")).to_be_visible()
        save_at(mobile, 6)
        mobile.goto(WEB + episode)
        mobile.get_by_role("link", name="Play episode").first.click()
        expect(mobile).to_have_url(WATCH)
        mobile.get_by_role("button", name="Start playback").click()
        expect(mobile.get_by_role("button", name="Resume", exact=True)).to_be_visible()
        screenshot(mobile, "mobile-resume.png")
        mobile.get_by_role("button", name="Start Over").click()
        playing = mobile.locator("video")
        expect(playing).to_be_visible()
        mobile.wait_for_function("document.querySelector('video')?.readyState >= 2")
        assert playing.evaluate("(v)=>v.currentTime") < 0.2
        playing.evaluate("(v)=>{v.currentTime=v.duration-.3; return v.play();}")
        mobile.wait_for_function("document.querySelector('video')?.ended")

        desktop.goto(WEB + "/profile")
        history = desktop.get_by_role("region", name="Viewing history")
        expect(history.get_by_text("Completed", exact=True)).to_be_visible()
        history.scroll_into_view_if_needed()
        screenshot(desktop, "profile-history.png")
        row = history.get_by_role("listitem").filter(has_text="The Last Monsoon")
        row.get_by_role("button", name="Remove from history").click()
        expect(row).to_have_count(0)
        sign_in(stranger, account(stranger))
        stranger.goto(WEB + "/watchlist")
        expect(stranger.get_by_text("No saved titles on this page.")).to_be_visible()
        stranger.goto(WEB + "/profile")
        expect(stranger.get_by_text("No viewing history on this page.")).to_be_visible()
        browser.close()
    print(
        "Chromium watchlist, isolated history, HLS/MP4 resume, stale writes, start-over and completion passed"
    )


if __name__ == "__main__":
    run()
