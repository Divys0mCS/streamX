"""Measure real room playback across two browser processes and API instances."""

import os
import shutil
from statistics import median

import hls_browser as auth
from playwright.sync_api import Page, expect, sync_playwright


def open_player(page: Page, label: str) -> None:
    page.get_by_role("button", name="Start playback").click()
    expect(page.get_by_label(label)).to_be_visible()
    page.wait_for_function("document.querySelector('video')?.readyState >= 2")


def playing(page: Page) -> None:
    # Chromium test flag deliberately permits user-initiated room autoplay.
    page.wait_for_function("!document.querySelector('video')?.paused")


def seek(page: Page, seconds: float) -> None:
    page.get_by_role("spinbutton", name="Seek position in seconds").fill(str(seconds))
    page.get_by_role("button", name="Seek for everyone").click()


def sample(page: Page) -> tuple[float, float]:
    return tuple(
        page.locator("video").evaluate(
            "video => [video.currentTime, performance.timeOrigin + performance.now()]"
        )
    )


def run() -> None:
    host_url = auth.WEB
    guest_url = os.environ["STREAMX_SECOND_WEB_URL"]
    with sync_playwright() as tools:
        options = {
            "executable_path": shutil.which("chromium"),
            "args": ["--autoplay-policy=no-user-gesture-required"],
        }
        first = tools.chromium.launch(**options)
        second = tools.chromium.launch(**options)
        host = first.new_page()
        guest = second.new_page()
        # Delay release of the initial Play snapshot until after Pause has arrived.
        guest.add_init_script("""
            const NativeSocket = window.WebSocket;
            window.WebSocket = class extends NativeSocket {
              set onmessage(handler) {
                super.onmessage = handler && ((event) => {
                  const value = JSON.parse(event.data);
                  if(value.playback?.sequence === 1 && value.type === 'snapshot')
                    setTimeout(() => handler(event), 850);
                  else handler(event);
                });
              }
            };
        """)
        auth.sign_in(host, auth.account(host))
        auth.WEB = guest_url
        auth.sign_in(guest, auth.account(guest))
        adaptive = os.getenv("STREAMX_SYNC_ADAPTIVE") == "1"
        specimens = [
            ("the-last-monsoon", "HLS player"),
            ("ember-line", "MP4 player"),
        ]
        if adaptive:
            specimens = [("the-last-monsoon", "HLS player")]
        for slug, label in specimens:
            host.goto(host_url + "/movies/" + slug)
            host.get_by_role("link", name="Host a watch party").click()
            host.get_by_role("button", name="Create private room").click()
            invite = host.get_by_role(
                "textbox", name="Share this invitation code"
            ).input_value()
            guest.goto(guest_url + "/rooms")
            guest.get_by_role("textbox", name="Invitation code").fill(invite)
            guest.get_by_role("button", name="Join room").click()
            open_player(host, label)
            open_player(guest, label)
            host.get_by_role("button", name="Play for everyone").click()
            playing(host)
            host.get_by_role("button", name="Pause for everyone").click()
            expect(
                guest.get_by_text("Room playback · Paused · Revision 2")
            ).to_be_visible()
            guest.wait_for_timeout(950)
            assert guest.locator("video").evaluate("(v)=>v.paused")
            expect(
                guest.get_by_text("Room playback · Paused · Revision 2")
            ).to_be_visible()
            assert guest.get_by_role("button", name="Seek for everyone").count() == 0

            seek(host, 4)
            guest.wait_for_function(
                "Math.abs(document.querySelector('video').currentTime - 4) < .45"
            )
            host.get_by_role("button", name="Play for everyone").click()
            playing(host)
            playing(guest)
            if adaptive:
                expect(guest.get_by_text("Protected adaptive HLS")).to_be_visible()
                host.get_by_role("combobox", name="Quality", exact=True).select_option(
                    label="720p"
                )
                guest.get_by_role("combobox", name="Quality", exact=True).select_option(
                    label="360p"
                )
                guest.get_by_role("combobox", name="Audio", exact=True).select_option(
                    "1"
                )
                guest.get_by_role(
                    "combobox", name="Subtitles", exact=True
                ).select_option("0")
                expect(host.get_by_text("Playing quality 720p")).to_be_visible()
                expect(guest.get_by_text("Playing quality 360p")).to_be_visible()
            playing_chat = f"Chat during {slug} playback"
            guest.get_by_role("textbox", name="Chat message").fill(playing_chat)
            guest.get_by_role("button", name="Send message").click()
            seek(host, 8)
            guest.wait_for_function("document.querySelector('video').currentTime > 7.8")
            host.wait_for_function("document.querySelector('video').currentTime > 7.8")
            expect(host.get_by_text(playing_chat, exact=True)).to_be_visible()
            for viewer in (host, guest):
                assert not viewer.locator("video").evaluate("(video) => video.paused")
                expect(
                    viewer.get_by_text("Room playback · Playing · Revision 5")
                ).to_be_visible()
            guest.wait_for_timeout(400)
            drift = []
            for _ in range(6):
                a, ta = sample(host)
                b, tb = sample(guest)
                drift.append(abs((b - a) * 1000 - (tb - ta)))
                guest.wait_for_timeout(250)
            assert max(drift) < 650, drift
            host.get_by_role("button", name="Pause for everyone").click()
            guest.wait_for_function("document.querySelector('video').paused")
            paused_gap = abs(sample(host)[0] - sample(guest)[0]) * 1000
            assert paused_gap < 650, paused_gap

            # Reopen playback in the guest process and bootstrap from the stored position.
            guest.reload()
            guest.get_by_role("button", name="Open room", exact=False).click()
            open_player(guest, label)
            guest.wait_for_function("document.querySelector('video').currentTime > 7.8")
            print(
                f"{'Adaptive HLS' if adaptive else label}: median drift {median(drift):.0f} ms, max {max(drift):.0f} ms, paused gap {paused_gap:.0f} ms"
            )
            host.get_by_role("button", name="Close room").click()
            expect(guest.get_by_text("Disconnected", exact=True)).to_be_visible()
        second.close()
        first.close()


if __name__ == "__main__":
    run()
