"""Capture real HLS playback, recovery, authorization and redacted traffic."""

import json
import os
import re
import secrets
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import Page, Response, Route, expect, sync_playwright

WEB = os.getenv("STREAMX_WEB_URL", "http://127.0.0.1:3000")
OUTPUT = os.getenv("STREAMX_HLS_EVIDENCE")
WATCH = re.compile(r"/watch/[a-f0-9-]{36}$")


def account(page: Page) -> tuple[str, str]:
    email = f"hls-{secrets.token_hex(5)}@example.com"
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


def sign_in(page: Page, credentials: tuple[str, str]) -> None:
    page.goto(WEB + "/login")
    page.get_by_label("Email address").fill(credentials[0])
    page.get_by_label("Password", exact=True).fill(credentials[1])
    page.get_by_role("button", name="Sign in", exact=True).click()
    expect(page).to_have_url(WEB + "/profile")


def start(
    page: Page, path: str, source: str, button: str = "Play title"
) -> tuple[str, float]:
    page.goto(WEB + path)
    page.get_by_role("link", name=button).first.click()
    expect(page).to_have_url(WATCH)
    started = time.monotonic()
    with page.expect_response(
        lambda r: r.url.endswith("/playback-api") and r.request.method == "POST"
    ) as created:
        page.get_by_role("button", name="Start playback").click()
    assert created.value.status == 201
    descriptor = created.value.json()
    assert descriptor["source_type"] == source
    video = page.locator("video")
    expect(video).to_be_visible()
    video.evaluate("(video)=>{void video.play().catch(()=>{});}")
    page.wait_for_function(
        "document.querySelector('video')?.currentTime>.1", timeout=20000
    )
    return descriptor["reference"], round((time.monotonic() - started) * 1000, 1)


def run() -> None:
    out = Path(OUTPUT) if OUTPUT else None
    if out:
        out.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, object]] = []
    timings: dict[str, float] = {}

    def track(response: Response) -> None:
        url = urlsplit(response.url)
        name = url.path.rsplit("/", 1)[-1]
        if not re.fullmatch(r"index\.m3u8|part[0-9]{4}\.ts", name):
            return
        rows.append(
            {
                "origin": "independent demo origin"
                if url.port == 8175
                else "protected same-origin",
                "object": name,
                "status": response.status,
                "content_type": response.header_value("content-type"),
                "content_length": response.header_value("content-length"),
            }
        )

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=shutil.which("chromium"))
        desktop = browser.new_page(viewport={"width": 1440, "height": 900})
        second = browser.new_page()
        mobile = browser.new_page(
            viewport={"width": 390, "height": 844},
            is_mobile=True,
            has_touch=True,
        )
        for page in (desktop, mobile):
            page.on("response", track)
        # Exercise MSE on desktop even if this Chromium also advertises native HLS.
        # Mobile retains the browser's real native feature detection.
        desktop.add_init_script("""
            const canPlay = HTMLMediaElement.prototype.canPlayType;
            HTMLMediaElement.prototype.canPlayType = function(type) {
              return type === 'application/vnd.apple.mpegurl' ? '' : canPlay.call(this, type);
            };
        """)
        user = account(desktop)
        sign_in(desktop, user)
        desktop.clock.install()
        local, timings["local_start_ms"] = start(
            desktop, "/movies/the-last-monsoon", "local_hls"
        )
        video = desktop.locator("video")
        assert video.get_attribute("src").startswith("blob:")  # type: ignore[union-attr]
        video.evaluate("(video)=>video.pause()")
        assert video.evaluate("(video)=>video.paused")
        desktop.get_by_label("Playback speed").select_option("1.25")
        assert video.evaluate("(video)=>video.playbackRate") == 1.25
        seek = time.monotonic()
        video.evaluate("(video)=>{ video.currentTime=12; void video.play(); }")
        desktop.wait_for_function(
            "(()=>{const v=document.querySelector('video'); return !v.seeking && v.currentTime>12.1})()"
        )
        timings["local_seek_ms"] = round((time.monotonic() - seek) * 1000, 1)
        if out:
            desktop.screenshot(path=out / "desktop-local-hls.png")
        assert second.request.get(WEB + local).status == 401
        sign_in(second, account(second))
        assert (
            second.request.get(WEB + local.replace("index.m3u8", "part0000.ts")).status
            == 404
        )
        src_before_renewal = video.get_attribute("src")
        state = desktop.request.get(WEB + local.removesuffix("/hls/index.m3u8")).json()
        deadline = datetime.fromisoformat(state["expires_at"])
        desktop.clock.set_system_time(deadline - timedelta(seconds=60))
        with desktop.expect_response(
            lambda r: r.url.endswith("/renew"), timeout=9000
        ) as renewed:
            desktop.evaluate("window.dispatchEvent(new Event('streamx-account'))")
        assert renewed.value.status == 200
        assert video.get_attribute("src") == src_before_renewal
        with desktop.expect_response(
            lambda r: r.request.method == "DELETE" and "/playback-api/" in r.url
        ) as revoked:
            desktop.get_by_role("button", name="End playback session").click()
        assert revoked.value.status == 204, (
            f"Playback revocation returned {revoked.value.status}"
        )
        expect(desktop.get_by_text("Playback session ended.")).to_be_visible()
        assert desktop.request.get(WEB + local).status == 404

        failure = 0
        desktop.add_init_script(
            """window.streamxWaiting = 0;
            document.addEventListener('waiting', () => window.streamxWaiting++, true);"""
        )

        def transient(route: Route) -> None:
            nonlocal failure
            if failure == 0:
                failure += 1
                route.abort("failed")
                return
            route.continue_()

        segment = "**/signal-hls/part0000.ts"
        desktop.route(segment, transient)
        remote, timings["remote_start_with_retry_ms"] = start(
            desktop,
            "/movies/signal-beyond",
            "remote_hls",
        )
        assert remote == "http://127.0.0.1:8175/signal-hls/index.m3u8"
        assert failure == 1 and desktop.evaluate("window.streamxWaiting") > 0
        desktop.unroute(segment, transient)
        if out:
            desktop.screenshot(path=out / "desktop-remote-hls.png")

        sign_in(mobile, user)
        _, timings["episode_mobile_start_ms"] = start(
            mobile,
            "/series/the-ledger-room",
            "local_hls",
            "Play episode",
        )
        assert mobile.evaluate("document.documentElement.scrollWidth") == 390
        if out:
            mobile.screenshot(path=out / "mobile-episode-hls.png")
        second.clock.install()
        _, timings["mp4_start_ms"] = start(
            second, "/tv-shows/sunday-table", "local_mp4", "Play episode"
        )
        second.clock.fast_forward("21:00")
        expect(
            second.get_by_text("Playback session expired. Start playback again.")
        ).to_be_visible()
        expect(second.locator("video")).to_have_count(0)
        for origin in ("protected same-origin", "independent demo origin"):
            assert any(
                r["origin"] == origin
                and r["object"] == "index.m3u8"
                and r["status"] == 200
                for r in rows
            )
            assert any(
                r["origin"] == origin
                and str(r["object"]).endswith(".ts")
                and r["status"] == 200
                for r in rows
            )
        if out:
            (out / "network.json").write_text(
                json.dumps({"requests": rows, "timings_ms": timings}, indent=2),
                encoding="utf-8",
            )
        print("Integrated HLS Chromium workflow passed", timings)
        browser.close()


if __name__ == "__main__":
    run()
