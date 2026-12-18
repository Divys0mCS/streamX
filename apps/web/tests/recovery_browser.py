"""Measure recovery on disposable local FastAPI, Next.js, PostgreSQL and Redis."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import urlopen

import hls_browser as auth
from playwright.sync_api import Page, expect, sync_playwright
from sync_browser import open_player, playing, sample, seek


def wait_for_api(port: int) -> None:
    deadline = monotonic() + 10
    while monotonic() < deadline:
        try:
            with urlopen(f"http://127.0.0.1:{port}/api/v1/ready", timeout=1):
                return
        except URLError:
            sleep(0.2)
    raise RuntimeError("Room API did not become ready")


def run() -> None:
    if os.getenv("STREAMX_RECOVERY_REDIS_CONTAINER") != "streamx-p34-recovery-test":
        raise RuntimeError("Use the dedicated disposable Redis container")
    repository = Path(__file__).resolve().parents[3]
    first_web = "http://127.0.0.1:13060"
    second_web = "http://127.0.0.1:13061"
    processes: dict[int, subprocess.Popen[bytes]] = {}

    def start_api(port: int) -> None:
        processes[port] = subprocess.Popen(
            [sys.executable, "-m", "app"],
            cwd=repository / "apps/api",
            env={**os.environ, "STREAMX_API_PORT": str(port)},
        )
        wait_for_api(port)

    def redis(operation: str) -> None:
        subprocess.run(
            ["docker", operation, "streamx-p34-recovery-test"],
            check=True,
            timeout=15,
            stdout=subprocess.DEVNULL,
        )

    def restore(page: Page, started: float, label: str) -> float:
        expect(page.get_by_text("Connected", exact=True)).to_be_visible(timeout=25000)
        playing(page)
        return round((monotonic() - started) * 1000)

    try:
        start_api(18160)
        start_api(18161)
        with sync_playwright() as tools:
            browser = tools.chromium.launch(
                executable_path=shutil.which("chromium"),
                args=["--autoplay-policy=no-user-gesture-required"],
            )
            host = browser.new_page()
            guest = browser.new_page()
            auth.WEB = first_web
            auth.sign_in(host, auth.account(host))
            auth.WEB = second_web
            auth.sign_in(guest, auth.account(guest))
            host.goto(first_web + "/movies/the-last-monsoon")
            host.get_by_role("link", name="Host a watch party").click()
            host.get_by_role("button", name="Create private room").click()
            invitation = host.get_by_role(
                "textbox", name="Share this invitation code"
            ).input_value()
            guest.goto(second_web + "/rooms")
            guest.get_by_role("textbox", name="Invitation code").fill(invitation)
            guest.get_by_role("button", name="Join room").click()
            open_player(host, "HLS player")
            open_player(guest, "HLS player")
            host.get_by_role("button", name="Play for everyone").click()
            playing(host)
            playing(guest)

            guest.context.set_offline(True)
            guest.evaluate("window.dispatchEvent(new Event('offline'))")
            expect(guest.get_by_text("Reconnecting…", exact=True)).to_be_visible()
            guest.wait_for_function("document.querySelector('video').paused")
            seek(host, 4)
            expect(
                host.get_by_text("Room playback · Playing · Revision 2")
            ).to_be_visible()
            started = monotonic()
            guest.context.set_offline(False)
            network = restore(guest, started, "network")
            expect(
                guest.get_by_text("Room playback · Playing · Revision 2")
            ).to_be_visible()
            guest.wait_for_function(
                "document.querySelector('video').currentTime >= 3.8"
            )

            # Restart the host API and confirm the guest keeps playing.
            processes[18160].kill()
            processes[18160].wait(8)
            expect(host.get_by_text("Reconnecting…", exact=True)).to_be_visible()
            playing(guest)
            expect(
                guest.get_by_text("Synthetic Viewer · participant · Online")
            ).to_be_visible()
            started = monotonic()
            start_api(18160)
            api = restore(host, started, "API")
            expect(
                host.get_by_text("Room playback · Playing · Revision 2")
            ).to_be_visible()
            seek(host, 8)
            expect(
                guest.get_by_text("Room playback · Playing · Revision 3")
            ).to_be_visible()

            redis("stop")
            expect(guest.get_by_text("Reconnecting…", exact=True)).to_be_visible(
                timeout=20000
            )
            expect(host.get_by_text("Reconnecting…", exact=True)).to_be_visible(
                timeout=20000
            )
            started = monotonic()
            redis("start")
            redis_ms = restore(guest, started, "Redis")
            restore(host, started, "Redis host")
            expect(
                guest.get_by_text("Room playback · Playing · Revision 3")
            ).to_be_visible()
            guest.wait_for_timeout(600)
            host_position, host_clock = sample(host)
            guest_position, guest_clock = sample(guest)
            drift = abs(
                (guest_position - host_position) * 1000 - (guest_clock - host_clock)
            )
            assert drift < 650, drift
            host.get_by_role("button", name="Pause for everyone").click()
            expect(
                guest.get_by_text("Room playback · Paused · Revision 4")
            ).to_be_visible()
            assert guest.locator("video").evaluate("(v) => v.paused")
            guest.reload()
            guest.get_by_role("button", name="Open room", exact=False).click()
            open_player(guest, "HLS player")
            guest.wait_for_function(
                "document.querySelector('video').currentTime >= 7.8"
            )
            print(
                f"Network {network} ms; API restart {api} ms; Redis restart {redis_ms} ms; post-recovery drift {drift:.0f} ms"
            )
            browser.close()
    finally:
        for process in processes.values():
            if process.poll() is None:
                process.terminate()
                process.wait(12)


if __name__ == "__main__":
    run()
