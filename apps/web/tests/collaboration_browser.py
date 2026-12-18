"""Verify private chat and moderation across two real Chromium sessions."""

import os
import shutil

import hls_browser as auth
from playwright.sync_api import expect, sync_playwright


def run() -> None:
    host_url = auth.WEB
    guest_url = os.environ["STREAMX_SECOND_WEB_URL"]
    with sync_playwright() as tools:
        browser = tools.chromium.launch(executable_path=shutil.which("chromium"))
        host = browser.new_page()
        guest = browser.new_page(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        )
        auth.sign_in(host, auth.account(host))
        auth.WEB = guest_url
        auth.sign_in(guest, auth.account(guest))
        host.goto(host_url + "/movies/the-last-monsoon")
        host.get_by_role("link", name="Host a watch party").click()
        host.get_by_role("button", name="Create private room").click()
        code = host.get_by_role(
            "textbox", name="Share this invitation code"
        ).input_value()
        guest.goto(guest_url + "/rooms")
        guest.get_by_role("textbox", name="Invitation code").fill(code)
        guest.get_by_role("button", name="Join room").click()
        expect(guest.get_by_text("Connected", exact=True)).to_be_visible()
        expect(
            host.get_by_text("Synthetic Viewer · participant · Online")
        ).to_be_visible()
        assert guest.evaluate("document.documentElement.scrollWidth") == 390

        guest.get_by_role("textbox", name="Chat message").fill("<b>Plain text</b>")
        guest.get_by_role("button", name="Send message").click()
        expect(host.get_by_text("<b>Plain text</b>", exact=True)).to_be_visible()
        assert host.get_by_role("region", name="Room chat").locator("b").count() == 0
        host.get_by_role("button", name="Report message").click()
        host.get_by_role("button", name="Review reported messages").click()
        expect(host.get_by_text("Reports: 1")).to_be_visible()
        host.get_by_role("button", name="Remove message").click()
        expect(guest.get_by_text("<b>Plain text</b>", exact=True)).to_have_count(0)
        host.get_by_role("button", name="Show chat").click()

        host.get_by_role("button", name="Mute Synthetic Viewer", exact=True).click()
        expect(
            host.get_by_role("button", name="Unmute Synthetic Viewer")
        ).to_be_visible()
        guest.get_by_role("textbox", name="Chat message").fill("Muted example")
        guest.get_by_role("button", name="Send message").click()
        expect(guest.get_by_text("Muted example", exact=True)).to_be_visible()
        expect(host.get_by_text("Muted example", exact=True)).to_have_count(0)
        host.get_by_role("button", name="Remove Synthetic Viewer", exact=True).click()
        expect(guest.get_by_text("Disconnected", exact=True)).to_be_visible()
        expect(
            host.get_by_role("button", name="Allow rejoining for Synthetic Viewer")
        ).to_be_visible()
        assert guest.get_by_role("region", name="Room chat").count() == 0
        browser.close()
    print(
        "Chromium desktop/mobile cross-instance chat, text safety, reporting, mute and removal passed"
    )


if __name__ == "__main__":
    run()
