"""Real Chromium private-room workflow across independent accounts."""

import shutil

from hls_browser import WEB, account, sign_in
from playwright.sync_api import expect, sync_playwright


def run() -> None:
    with sync_playwright() as tools:
        browser = tools.chromium.launch(executable_path=shutil.which("chromium"))
        host = browser.new_page()
        guest = browser.new_page(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        )
        sign_in(host, account(host))
        sign_in(guest, account(guest))
        host.goto(WEB + "/movies/the-last-monsoon")
        host.get_by_role("link", name="Host a watch party").click()
        host.get_by_role("button", name="Create private room").click()
        share = host.get_by_role("textbox", name="Share this invitation code")
        expect(share).to_be_visible()
        invite = share.input_value()
        expect(host.get_by_text("Connected", exact=True)).to_be_visible()

        guest.goto(WEB + "/rooms")
        guest.get_by_role("textbox", name="Invitation code").fill(invite)
        guest.get_by_role("button", name="Join room").click()
        expect(guest.get_by_text("Connected", exact=True)).to_be_visible()
        expect(
            host.get_by_text("Synthetic Viewer · participant · Online")
        ).to_be_visible()
        expect(guest.get_by_text("Synthetic Viewer · host · Online")).to_be_visible()
        assert guest.evaluate("document.documentElement.scrollWidth") == 390
        expect(guest.get_by_role("button", name="Close room")).to_have_count(0)

        guest.reload()
        expect(
            host.get_by_text("Synthetic Viewer · participant · Offline")
        ).to_be_visible()
        guest.get_by_role("button", name="Open room", exact=False).click()
        expect(
            host.get_by_text("Synthetic Viewer · participant · Online")
        ).to_be_visible()
        guest.get_by_role("button", name="Leave room").click()
        expect(
            host.get_by_text("Synthetic Viewer · participant", exact=False)
        ).to_have_count(0)
        host.get_by_role("button", name="Close room").click()
        expect(host.get_by_text("No open rooms.")).to_be_visible()
        browser.close()
    print(
        "Chromium desktop/mobile create, join, presence, reconnect, leave and close passed"
    )


if __name__ == "__main__":
    run()
