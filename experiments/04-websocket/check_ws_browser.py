"""Two real Chromium contexts. Drop one application pong to trigger stale cleanup."""

import json
from pathlib import Path
import re
from shutil import which
from typing import Any

from playwright.sync_api import Page, expect, sync_playwright

from local_server import running


def monitor(page: Page) -> list[int]:
    cdp = page.context.new_cdp_session(page)
    cdp.send("Network.enable")
    statuses: list[int] = []

    def request(data: dict[str, Any]) -> None:
        headers = data["request"]["headers"]
        print(
            "Handshake",
            {
                k: v
                for k, v in headers.items()
                if k.lower()
                in ("connection", "origin", "upgrade", "sec-websocket-version")
            },
        )

    def response(data: dict[str, Any]) -> None:
        info = data["response"]
        statuses.append(info["status"])
        print(
            info["status"],
            info["statusText"],
            {
                k: v
                for k, v in info["headers"].items()
                if k.lower() in ("upgrade", "connection")
            },
        )

    cdp.on("Network.webSocketWillSendHandshakeRequest", request)
    cdp.on("Network.webSocketHandshakeResponseReceived", response)

    def frame(data: dict[str, Any]) -> None:
        response_data = data["response"]
        if response_data["opcode"] == 1:
            print("Frame", response_data["payloadData"])

    cdp.on("Network.webSocketFrameSent", frame)
    cdp.on("Network.webSocketFrameReceived", frame)
    return statuses


with running(0.9) as (url, _), sync_playwright() as p:
    browser = p.chromium.launch(executable_path=which("chromium"))
    a, b = [browser.new_context().new_page() for _ in range(2)]
    statuses = [monitor(a), monitor(b)]
    for page in (a, b):
        page.goto(url)
        page.locator("#connect").click()
        expect(page.locator("#status")).to_have_text("Connected")
    for page in (a, b):
        expect(page.locator("#count")).to_have_text("2")
    first = b.locator("#identity").inner_text()
    for page, other, text in ((a, b, "hello streamX"), (b, a, "<b>plain text</b>")):
        page.locator("#text").fill(text)
        page.locator("#send").click()
        expect(other.locator("#incoming")).to_contain_text(text)
        assert other.locator("#incoming b").count() == 0
    for page in (a, b):
        expect(page.locator("#beat")).to_contain_text("Pong sent")
    shots = Path(__file__).parent / "screenshots"
    shots.mkdir(exist_ok=True)
    for name, page, text in (("A", a, "hello streamX"), ("B", b, "<b>plain text</b>")):
        expect(page.locator("#latency")).to_have_text(re.compile(r"^\d+\.\d{2} ms$"))
        print("Echo RTT", name, page.locator("#latency").inner_text())
        page.locator("#incoming button").filter(has_text=text).first.click()
        inspected = json.loads(page.locator("#json").inner_text())
        assert inspected["payload"]["text"] == text
        assert inspected["sender_id"] == page.locator("#identity").inner_text()
        page.screenshot(path=shots / f"client-{name}.png", full_page=True)
    a.evaluate("socket.send('{')")
    expect(a.locator("#error")).to_have_text("invalid_json")
    expect(b.locator("#error")).to_be_empty()
    a.evaluate("socket.dispatchEvent(new MessageEvent('message',{data:'{'}))")
    expect(a.locator("#error")).to_have_text("Invalid server event")
    a.set_viewport_size({"width": 390, "height": 844})
    assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
    a.set_viewport_size({"width": 1280, "height": 720})
    # Only the current socket loses the next pong. The server closes it.
    b.evaluate("""() => {
      const ws=socket, original=ws.send.bind(ws);
      ws.send = data => {
        if (JSON.parse(data).type === 'heartbeat.pong') { ws.send=original; return; }
        original(data);
      };
    }""")
    expect(b.locator("#timeline")).to_contain_text("Close 4001")
    expect(b.locator("#timeline")).to_contain_text("Retry 1")
    print("Close 4001", b.locator("#retry").inner_text())
    expect(b.locator("#retry")).to_have_text("Reconnected")
    assert b.locator("#identity").inner_text() != first
    expect(a.locator("#count")).to_have_text("2")
    b.locator("#text").fill("back online")
    b.locator("#send").click()
    expect(a.locator("#incoming")).to_contain_text("back online")
    b.locator("#disconnect").click()
    expect(b.locator("#timeline")).to_contain_text("Close 1000")
    expect(a.locator("#count")).to_have_text("1")
    b.wait_for_timeout(1100)
    expect(b.locator("#status")).to_have_text("Disconnected")
    assert statuses == [[101], [101, 101]]
    print("Intentional close 1000, no retry. Handshakes", statuses)
    a.locator("#disconnect").click()
    expect(a.locator("#timeline")).to_contain_text("Close 1000")
    expect(a.locator("#timeline")).to_contain_text("connection.left")
    a.locator("#clear").click()
    for log in ("incoming", "outgoing", "timeline"):
        expect(a.locator("#" + log)).to_be_empty()
    expect(a.locator("#json")).to_have_text("Select an event")
    browser.close()
