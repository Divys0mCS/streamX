"""Two-viewer rolling HLS and adaptive playback on the isolated P4.2 stack."""

import os
import re
import secrets
import shutil
import subprocess
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

from hls_browser import WEB, account, sign_in
from live_browser import command
from playwright.sync_api import Page, expect, sync_playwright


def play(page: Page, name: str) -> None:
    page.goto(WEB + "/live-tv")
    page.get_by_role("button", name="Watch " + name).click(timeout=25000)
    page.wait_for_function("document.querySelector('video')?.readyState >= 2")
    page.locator("video").evaluate("(video) => video.play()")
    page.wait_for_function("document.querySelector('video')?.currentTime > 0.2")


def run() -> None:
    assert urlsplit(WEB).hostname == "127.0.0.1"
    output = Path(os.environ["STREAMX_TEST_LIVE_ROOT"])
    with sync_playwright() as tools:
        browser = tools.chromium.launch(
            executable_path=shutil.which("chromium"),
            args=["--autoplay-policy=no-user-gesture-required"],
        )
        admin, viewer, other, anonymous = (browser.new_page() for _ in range(4))
        credentials = account(admin)
        subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                "streamx-p42-test-postgres-1",
                "psql",
                "-U",
                "streamx",
                "-d",
                "streamx",
                "-v",
                "ON_ERROR_STOP=1",
                "-v",
                "email=" + credentials[0],
            ],
            input=b"UPDATE users SET role='admin' WHERE email=:'email';\n",
            stdout=subprocess.DEVNULL,
            check=True,
            timeout=10,
        )
        sign_in(admin, credentials)
        sign_in(viewer, account(viewer))
        sign_in(other, account(other))
        suffix = secrets.token_hex(3)
        name = "Rolling Live " + suffix
        admin.goto(WEB + "/admin/live")
        admin.get_by_label("Channel name").fill(name)
        admin.get_by_label("Channel slug").fill("rolling-live-" + suffix)
        admin.get_by_label("Published in Live TV").check()
        admin.get_by_role("button", name="Save channel").click()
        expect(admin.get_by_text("Channel saved.")).to_be_visible()
        admin.get_by_label("Rights note").fill("Synthetic test")
        admin.get_by_label("I confirm this stream is authorized.").check()
        admin.get_by_role("button", name="Schedule broadcast").click()
        publish = admin.get_by_label("Publisher stream path").input_value()
        identifier = publish.split("?")[0]
        base = WEB + f"/live-api/broadcasts/{identifier}/"
        start = monotonic()
        seen: set[str] = set()
        viewer.on(
            "response",
            lambda response: seen.add(urlsplit(response.url).path)
            if "/live-api/broadcasts/" in response.url and response.status == 200
            else None,
        )
        with subprocess.Popen(
            command(publish, 82), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ) as publisher:
            try:
                play(viewer, name)
                startup = (monotonic() - start) * 1000
                latency = (
                    monotonic()
                    - start
                    - viewer.locator("video").evaluate("(v)=>v.currentTime")
                ) * 1000
                play(other, name)
                master = viewer.request.get(base + "live.m3u8")
                assert (
                    master.ok
                    and "v0.m3u8" in master.text()
                    and "v1.m3u8" in master.text()
                )
                assert anonymous.request.get(base + "live.m3u8").status == 401
                assert anonymous.request.get(base + "v0.m3u8").status == 401
                variant = viewer.request.get(base + "v0.m3u8").text()
                sample = re.search(r"^v0-part\d+\.ts$", variant, re.M)
                assert sample and anonymous.request.get(base + sample[0]).status == 401
                assert "#EXT-X-PROGRAM-DATE-TIME:" in variant
                before = int(re.search(r"#EXT-X-MEDIA-SEQUENCE:(\d+)", variant)[1])
                expect(viewer.get_by_text("LIVE · 360p", exact=True)).to_be_visible(
                    timeout=12000
                )
                cdp = viewer.context.new_cdp_session(viewer)
                cdp.send("Network.enable")
                cdp.send("Network.setCacheDisabled", {"cacheDisabled": True})

                def network(offline: bool, rate: int) -> None:
                    cdp.send(
                        "Network.emulateNetworkConditions",
                        {
                            "offline": offline,
                            "latency": 20,
                            "downloadThroughput": rate,
                            "uploadThroughput": 5_000_000,
                        },
                    )

                network(False, 65_000)
                expect(viewer.get_by_text(re.compile(r"240p$"))).to_be_visible(
                    timeout=25000
                )
                after = int(
                    re.search(
                        r"#EXT-X-MEDIA-SEQUENCE:(\d+)",
                        viewer.request.get(base + "v0.m3u8").text(),
                    )[1]
                )
                assert after > before
                assert len([path for path in seen if path.endswith(".ts")]) >= 5
                folder = output / identifier.replace("-", "")
                assert len(list(folder.glob("*.ts"))) <= 18
                assert (
                    sum(path.stat().st_size for path in folder.glob("*.ts"))
                    < 48 * 1024 * 1024
                )

                network(True, 0)
                viewer.wait_for_function(
                    "document.querySelector('video').readyState < 3", timeout=15000
                )
                stalled = viewer.locator("video").evaluate("(v)=>v.currentTime")
                other_before = other.locator("video").evaluate("(v)=>v.currentTime")
                network(False, 5_000_000)
                restored = monotonic()
                viewer.wait_for_function(
                    "(p)=>document.querySelector('video').currentTime > p+.5",
                    arg=stalled,
                    timeout=18000,
                )
                recovery = (monotonic() - restored) * 1000
                assert (
                    other.locator("video").evaluate("(v)=>v.currentTime")
                    >= other_before
                )

                video = viewer.locator("video")
                behind = video.evaluate("""v => {
                  const first = v.seekable.start(0);
                  v.pause();
                  v.currentTime = first;
                  return first;
                }""")
                viewer.wait_for_function("!document.querySelector('video').seeking")
                viewer.get_by_role("button", name="Go live", exact=True).click()
                viewer.wait_for_function(
                    """behind => {
                  const v = document.querySelector('video');
                  const end = v.seekable.end(v.seekable.length - 1);
                  return !v.paused && !v.seeking && v.currentTime > behind + 1 &&
                    end - v.currentTime <= 6.5;
                }""",
                    arg=behind,
                )
                publisher.terminate()
                publisher.wait(timeout=8)
                expect(
                    viewer.get_by_text("This broadcast has ended", exact=False)
                ).to_be_visible(timeout=28000)
                assert viewer.request.get(base + "live.m3u8").status == 404
                expect(viewer.get_by_label("Live HLS player")).to_have_count(0)
                deadline = monotonic() + 5
                while folder.exists() and monotonic() < deadline:
                    viewer.wait_for_timeout(100)
                assert not folder.exists()
                print(
                    f"Startup {startup:.0f} ms; approximate publisher-to-playhead {latency:.0f} ms; "
                    f"viewer network recovery {recovery:.0f} ms; rolling media sequence {before} → {after}"
                )
            finally:
                if publisher.poll() is None:
                    publisher.kill()
        browser.close()


if __name__ == "__main__":
    run()
