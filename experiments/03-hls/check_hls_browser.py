"""Playwright test with an isolated loopback server and real HTTP failures."""

from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import Browser, Response, sync_playwright

from pack import PLAYLIST, SEGMENTS
from serve import ASSETS, Handler
from http.server import ThreadingHTTPServer


def exercise(
    browser: Browser, url: str, failure: str = "", fallback: bool = False
) -> None:
    page = browser.new_page()
    if fallback:
        page.add_init_script("""const original = HTMLMediaElement.prototype.canPlayType;
        HTMLMediaElement.prototype.canPlayType = function(type) {
          return type === 'application/vnd.apple.mpegurl' ? '' : original.call(this, type);
        };""")
    page.set_default_timeout(15000)
    seen: list[tuple[str, int]] = []

    def capture(response: Response) -> None:
        name = response.url.split("/")[-1]
        if name.endswith((".ts", ".m3u8")):
            seen.append((name, response.status))
            print(name, response.status, flush=True)

    page.on("response", capture)

    def wait_for(condition: str, arg: float | None = None) -> None:
        for _ in range(150):
            if page.evaluate(condition, arg):
                return
            page.wait_for_timeout(100)
        raise AssertionError(condition)

    page.goto(url)
    video = page.locator("video")
    if not failure:
        wait_for("video.readyState>=1")
        if fallback:
            assert page.locator("#mode").inner_text() == "HLS.js 1.6.13"
    page.evaluate("() => {video.play().catch(() => {})}")
    if failure:
        page.locator("button").wait_for(state="visible")
        assert page.locator("#error").inner_text()
        assert (failure, 422 if failure == PLAYLIST else 404) in seen
        print("Controlled failure:", page.locator("#error").inner_text())
    else:
        wait_for("video.currentTime > .35 && video.videoWidth === 640")
        assert abs(video.evaluate("v => v.duration") - 8) < 0.1
        video.evaluate("v => {v.pause(); v.volume=.25}")
        paused = video.evaluate("v => v.currentTime")
        page.wait_for_timeout(250)
        assert (
            video.evaluate("v => v.paused && v.volume===.25 && v.currentTime") == paused
        )
        for target in (6.25, 1):
            video.evaluate("(v,t) => v.currentTime=t", target)
            wait_for(
                "t => !video.seeking && video.readyState>=2 && Math.abs(video.currentTime-t)<.1",
                arg=target,
            )
        video.evaluate("v => v.play()")
        wait_for("video.currentTime>1.4")
        wait_for("video.ended")
        assert not page.locator("#error").inner_text()
        for name in (PLAYLIST, *SEGMENTS):
            assert (name, 200) in seen
            assert name in page.locator("ol").inner_text()
        print(page.locator("aside").inner_text())
    page.close()


with sync_playwright() as p, ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        browser = p.chromium.launch(executable_path=which("chromium"))
        url = f"http://127.0.0.1:{server.server_port}/"
        exercise(browser, url, fallback=True)
        exercise(browser, url)
        with TemporaryDirectory() as temp:
            for name in (PLAYLIST, SEGMENTS[0]):
                path = Path(temp).resolve() / name
                if name == PLAYLIST:
                    path.write_text("#EXTM3U")
                key = "/" + name
                with patch.dict(ASSETS, {key: (path, ASSETS[key][1])}):
                    exercise(browser, url, name)
        browser.close()
    finally:
        server.shutdown()
        thread.join()
