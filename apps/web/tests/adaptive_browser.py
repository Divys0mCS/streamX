"""Exercise adaptive HLS from a real local worker in isolated Chromium."""

import json
import os
import re
import shutil
import time
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from hls_browser import WEB, account, sign_in, start
from playwright.sync_api import Response, expect, sync_playwright


def run() -> None:
    database = os.environ["STREAMX_INGEST_BROWSER_DATABASE_URL"]
    parsed = urlsplit(database)
    assert parsed.hostname in {"localhost", "127.0.0.1"}
    assert parsed.path.endswith("_test") and urlsplit(WEB).hostname == "127.0.0.1"
    media = Path(os.environ["STREAMX_INGEST_BROWSER_MP4"])
    assert media.stat().st_size < 20 * 1024 * 1024
    responses: list[tuple[str, int]] = []

    def track(response: Response) -> None:
        path = urlsplit(response.url).path
        if "/abr/" in path:
            responses.append((path.rsplit("/", 1)[-1], response.status))

    with sync_playwright() as tools:
        browser = tools.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page()
        stranger = browser.new_page()
        page.on("response", track)
        credentials = account(page)
        with psycopg.connect(database) as connection:
            connection.execute(
                "UPDATE users SET role = 'admin' WHERE email = %s", (credentials[0],)
            )
            cursor = connection.execute(
                "SELECT p.id FROM playables p JOIN titles t ON p.movie_id=t.id "
                "WHERE t.slug='the-last-monsoon'"
            )
            row = cursor.fetchone()
            assert row
            playable = row[0]
        sign_in(page, credentials)
        csrf = page.request.get(WEB + "/account-api/csrf").json()["token"]
        queued = page.request.put(
            WEB + f"/admin-api/uploads/{playable}?backend=local&transcode=true",
            data=media.read_bytes(),
            headers={
                "Origin": WEB,
                "X-CSRF-Token": csrf,
                "Content-Type": "video/mp4",
                "X-StreamX-Provenance": json.dumps(
                    {
                        "rights_holder": "Synthetic browser fixture",
                        "license": "Self-created",
                        "origin": "FFmpeg",
                        "confirmed": True,
                    }
                ),
            },
        )
        assert queued.status == 202, queued.text()
        job = queued.json()["id"]
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            state = page.request.get(WEB + f"/admin-api/jobs/{job}").json()
            if state["status"] in {"succeeded", "dead", "cancelled"}:
                break
            time.sleep(0.5)
        assert state["status"] == "succeeded", state["status"]
        page.goto(WEB + "/admin")
        job_row = page.get_by_role("listitem").filter(has_text=job[:8])
        job_row.get_by_text("Validated renditions", exact=True).click()
        expect(job_row.get_by_text("Adaptive HLS ready", exact=False)).to_be_visible()
        cdp = page.context.new_cdp_session(page)
        cdp.send("Network.enable")
        cdp.send("Network.setCacheDisabled", {"cacheDisabled": True})

        def bandwidth(rate: int) -> None:
            cdp.send(
                "Network.emulateNetworkConditions",
                {
                    "offline": False,
                    "latency": 20,
                    "downloadThroughput": rate,
                    "uploadThroughput": 5_000_000,
                    "connectionType": "ethernet",
                },
            )

        bandwidth(6_000_000)
        master, startup = start(page, "/movies/the-last-monsoon", "local_mp4")
        assert master.endswith("/abr/master.m3u8")
        video = page.locator("video")
        quality = page.get_by_role("combobox", name="Quality", exact=True)
        expect(quality).to_have_value("-1")
        expect(page.get_by_text("Playing quality 720p")).to_be_visible(timeout=25000)
        assert stranger.request.get(WEB + master).status == 401
        sign_in(stranger, account(stranger))
        assert stranger.request.get(WEB + master).status == 404

        before = video.evaluate("(video) => video.currentTime")
        quality.select_option(label="480p")
        expect(page.get_by_text("Playing quality 480p")).to_be_visible(timeout=15000)
        assert video.evaluate("(video) => video.currentTime") >= before - 0.25
        quality.select_option(label="Auto")
        expect(page.get_by_text("Playing quality 720p")).to_be_visible(timeout=15000)
        bandwidth(100_000)
        seek = time.monotonic()
        video.evaluate("(video) => { video.currentTime = 31; }")
        expect(
            page.get_by_text(re.compile(r"Playing quality (360|480)p"))
        ).to_be_visible(timeout=25000)
        page.wait_for_function(
            "document.querySelector('video').currentTime > 31.25", timeout=25000
        )
        seek_ms = round((time.monotonic() - seek) * 1000)
        assert any(
            name == "master.m3u8" and status == 200 for name, status in responses
        )
        assert any(
            name.endswith(".m4s") and status == 200 for name, status in responses
        )
        bandwidth(6_000_000)
        package = state["renditions"]["hls"]
        if package["audio_tracks"] > 1:
            with page.expect_response(
                lambda response: response.url.endswith("/abr/a1.m3u8")
            ) as alternate:
                page.get_by_role("combobox", name="Audio", exact=True).select_option(
                    "1"
                )
            assert alternate.value.status == 200
        if package["subtitle_tracks"]:
            with page.expect_response(
                lambda response: response.url.endswith("/abr/s0.vtt")
            ) as captions:
                page.get_by_role(
                    "combobox", name="Subtitles", exact=True
                ).select_option("0")
            assert captions.value.status == 200
            page.wait_for_function(
                "Array.from(document.querySelector('video').textTracks).some(track => track.cues?.length > 0)"
            )
        print(
            f"Chromium adaptive 720p → 480p manual → 720p Auto → lower Auto; "
            f"startup {startup} ms; throttled seek {seek_ms} ms; {len(responses)} HLS responses"
        )
        browser.close()


if __name__ == "__main__":
    run()
