"""Optional smoke test against the running lab using installed Chromium."""

from shutil import which

from playwright.sync_api import sync_playwright

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(executable_path=which("chromium"))
    page = browser.new_page()
    page.set_default_timeout(8000)
    page.on(
        "response",
        lambda r: print(
            r.url,
            r.request.headers.get("range"),
            r.status,
            r.headers.get("content-range"),
        ),
    )
    page.goto("http://127.0.0.1:8000/")
    video = page.locator("video")
    video.evaluate("v => v.play()")
    page.wait_for_function("video.currentTime > 0.3 && video.videoWidth > 0")
    video.evaluate("v => v.pause()")
    paused = video.evaluate("v => v.currentTime")
    page.wait_for_timeout(250)
    assert video.evaluate("v => v.paused && v.currentTime") == paused
    print("Paused at", paused)
    for target in (7, 2):
        video.evaluate("(v, t) => v.currentTime = t", target)
        page.wait_for_function(
            "t => !video.seeking && video.readyState >= 2 && Math.abs(video.currentTime-t)<0.1",
            arg=target,
        )
        print("Seeked to", target)
    video.evaluate("v => v.play()")
    page.wait_for_function("video.currentTime > 2.3")
    print("Resumed")
    browser.close()
