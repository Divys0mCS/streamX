"""Real browser media, control, failure and recovery checks on loopback."""

import json
from pathlib import Path
from shutil import which
from time import monotonic
from typing import Any

from playwright.sync_api import Page, Response, Route, expect, sync_playwright
from party_test_server import running

OUT = Path(__file__).resolve().parent / "evidence"
OUT.mkdir(exist_ok=True)
observations: dict[str, Any] = {}
traffic: dict[str, list[str]] = {}
errors: list[str] = []
held: list[Route] = []


def track(page: Page, label: str) -> None:
    traffic[label] = []

    def observe(response: Response) -> None:
        name = response.url.split("/")[-1]
        if response.status == 200 and name.endswith((".m3u8", ".ts")):
            traffic[label].append(name)

    page.on("response", observe)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(8000)


def wait(page: Page, expr: str, timeout: float = 10) -> None:
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        if page.evaluate(expr):
            return
        page.wait_for_timeout(50)
    raise AssertionError((expr, page.locator("body").inner_text()[:850]))


def join(page: Page, room: str) -> None:
    page.locator("#code").fill(room)
    page.locator("#join").click()
    expect(page.locator("#role")).to_have_text("Guest")


def sample(label: str, *pages: Page) -> None:
    # Sample each client against its own contemporaneous estimate.
    rows = []
    for _ in range(5):
        rows.append(
            [
                page.evaluate(
                    "1000*(video.currentTime-position(state,now()+clock.offset))"
                )
                for page in pages
            ]
        )
        pages[0].wait_for_timeout(120)
    observations[label] = rows
    print(
        label,
        "max abs ms",
        [round(max(abs(row[i]) for row in rows), 2) for i in range(len(pages))],
        flush=True,
    )
    assert max(abs(value) for row in rows for value in row) <= 250


def aligned(*pages: Page) -> None:
    for page in pages:
        wait(
            page,
            "state && clock && !video.paused && !waiting && !video.seeking && video.readyState>=3 && Math.abs(video.currentTime-position(state,now()+clock.offset)) < .1",
        )


def seek(host: Page, target: int) -> None:
    expect(host.locator("#seek")).to_be_enabled()
    host.locator("#seek").evaluate(
        "(s,t)=>{s.value=t;s.dispatchEvent(new Event('change'))}", target
    )


with running() as (url, _), sync_playwright() as p:
    browser = p.chromium.launch(executable_path=which("chromium"))

    def tab(label: str, library: bool = False) -> Page:
        page = browser.new_context(viewport={"width": 1280, "height": 1000}).new_page()
        track(page, label)
        page.goto(url + ("/?engine=hlsjs" if library else "/"))
        wait(page, "clock && video.readyState>=2")
        return page

    a = tab("host")
    a.locator("#create").click()
    expect(a.locator("#role")).to_have_text("Host")
    code = a.locator("#room").inner_text()
    b = tab("guest", True)
    join(b, code)
    expect(a.locator("#count")).to_have_text("2")
    assert b.locator("#play").is_disabled()
    a.locator("#play").click()
    aligned(a, b)
    sample("playing", a, b)
    a.locator("#play").click()
    for page in (a, b):
        wait(
            page,
            "state.revision===2 && video.paused && !video.seeking && Math.abs(video.currentTime-state.position)<.08",
        )
    sample("paused", a, b)
    for target, label in [(36, "forward"), (4, "backward")]:
        seek(a, target)
        for page in (a, b):
            wait(
                page,
                f"state.position==={target} && !video.seeking && Math.abs(video.currentTime-{target})<.08",
            )
        sample(label, a, b)
    b.evaluate("send('playback.play',{revision:state.revision})")
    expect(b.locator("#error")).to_have_text("host_only")
    assert a.evaluate("state.revision===4 && video.paused")
    a.locator("#play").click()
    aligned(a, b)
    c = tab("late")
    # Simulate one autoplay denial, then use the real user-gesture control.
    c.evaluate("""() => {
      const play=video.play.bind(video);
      video.play=()=>{video.play=play;return Promise.reject(new DOMException("Test","NotAllowedError"));};
    }""")
    join(c, code)
    c.locator("#unlock").click()
    aligned(a, b, c)
    sample("late", a, b, c)
    other = tab("other")
    other.locator("#create").click()
    expect(other.locator("#role")).to_have_text("Host")
    assert other.evaluate("state.revision===0 && state.count===1 && !state.playing")
    previous = b.evaluate("session.id")
    b.evaluate("socket.close(4000,'Integration test')")
    expect(a.locator("#count")).to_have_text("2")
    expect(a.locator("#count")).to_have_text("3")
    wait(b, "state && state.count===3")
    assert b.evaluate("session.id") == previous
    aligned(a, b, c)
    sample("reconnect", a, b, c)
    # Hold only this guest's actual HTTP response. The host keeps playing.
    b.route("**/part25.ts", lambda route: held.append(route))
    seek(a, 50)
    wait(b, "state.position===50 && (waiting || video.seeking || video.readyState<2)")
    wait(a, "state.playing && video.currentTime>50 && !video.seeking")
    b.wait_for_timeout(1200)
    print(
        "held", len(held), traffic["guest"], a.evaluate("video.currentTime"), flush=True
    )
    assert held and a.evaluate("state.playing && video.currentTime>51")
    print(
        "Guest during hold",
        b.evaluate("[video.readyState,video.seeking,waiting]"),
        flush=True,
    )
    assert b.evaluate("video.readyState<2 && state.playing")
    for route in held:
        route.continue_()
    b.unroute("**/part25.ts")
    aligned(a, b, c)
    sample("buffer_recovery", a, b, c)
    seek(a, 12)
    wait(b, "state.position===12 && video.currentTime<15")
    aligned(a, b)
    b.evaluate("video.currentTime-=.26")
    wait(b, "video.playbackRate===1.05")
    wait(
        b,
        "video.playbackRate===1 && Math.abs(video.currentTime-position(state,now()+clock.offset))<.1",
    )
    sample("rate_recovery", a, b)
    for page, label in ((a, "host"), (b, "guest")):
        page.locator("#events button").filter(
            has_text="IN playback.state"
        ).first.click()
        page.screenshot(path=OUT / f"{label}.png", full_page=True)
    print(
        "Guest corrections",
        b.locator("#events").inner_text().splitlines()[:30],
        flush=True,
    )
    assert other.evaluate(
        "state.revision===0 && state.count===1 && video.currentTime===0"
    )
    metrics = {
        key: page.evaluate("({corrections,clock})")
        for key, page in (("host", a), ("guest", b), ("late", c))
    }
    for page in (a, b, c):
        assert page.evaluate("!document.body.innerText.includes(session.token)")
    a.evaluate("socket.close(4000,'Host recovery test')")
    wait(b, "!state.playing && video.paused")
    wait(a, "state && session.id===state.host_id && !state.playing")
    expect(b.locator("#count")).to_have_text("3")
    a.locator("#restart").click()
    wait(b, "state.position===0 && video.currentTime<.1")
    wait(a, "state.position===0 && !video.seeking && video.currentTime<.1")
    seek(a, 59)
    wait(a, "state.position===59")
    wait(b, "state.position===59 && !video.seeking")
    a.locator("#play").click()
    wait(b, "state.position===60 && !state.playing && video.paused")
    a.locator("#play").click()
    wait(b, "state.playing && state.position===0")
    aligned(a, b)
    b.locator("#leave").click()
    expect(a.locator("#count")).to_have_text("2")
    b.wait_for_timeout(800)
    expect(b.locator("#status")).to_have_text("Offline")
    b.locator("#reconnect").click()
    expect(b.locator("#status")).to_have_text("Connected")
    expect(b.locator("#create")).to_be_enabled()
    expect(a.locator("#count")).to_have_text("2")
    a.locator("#leave").click()
    expect(c.locator("#create")).to_be_visible()
    for key, requests in traffic.items():
        print(key, len(requests), requests[:6])
        assert "index.m3u8" in requests and any(
            name.endswith(".ts") for name in requests
        )
    assert not errors, errors
    (OUT / "observations.json").write_text(
        json.dumps(
            dict(drift_ms=observations, requests=traffic, metrics=metrics), indent=2
        ),
        encoding="utf8",
    )
    browser.close()
