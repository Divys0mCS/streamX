"""Chromium guide, live DVR and approved replay in the isolated Compose lab."""

import re
import secrets
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from time import monotonic
from urllib.parse import urlsplit

from hls_browser import WEB, account, sign_in
from live_browser import command
from playwright.sync_api import TimeoutError, expect, sync_playwright


def run() -> None:
    assert urlsplit(WEB).hostname == "127.0.0.1"
    with sync_playwright() as tools:
        browser = tools.chromium.launch(
            executable_path=shutil.which("chromium"),
            args=["--autoplay-policy=no-user-gesture-required"],
        )
        admin, viewer = browser.new_page(), browser.new_page()
        credentials = account(admin)
        subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                "streamx-p43-test-postgres-1",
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
        suffix = secrets.token_hex(3)
        name = "DVR Lab " + suffix
        admin.goto(WEB + "/admin/live")
        admin.get_by_label("Channel name").fill(name)
        admin.get_by_label("Channel slug").fill("dvr-" + suffix)
        admin.get_by_label("Published in Live TV").check()
        admin.get_by_role("button", name="Save channel").click()
        expect(admin.get_by_text("Channel saved.")).to_be_visible()
        stamp = datetime.now(UTC)
        admin.get_by_label("Program name").fill("Synthetic Evening")
        admin.get_by_label("Starts at").fill(
            (stamp - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M")
        )
        admin.get_by_label("Ends at").fill(
            (stamp + timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M")
        )
        admin.get_by_role("button", name="Add program").click()
        expect(
            admin.get_by_role("button", name="Remove Synthetic Evening")
        ).to_be_visible()
        viewer.goto(WEB + "/live-tv")
        viewer.get_by_role("button", name="Guide for " + name).click()
        expect(
            viewer.get_by_role("region", name="Program guide").get_by_text(
                "Synthetic Evening", exact=True
            )
        ).to_be_visible()
        expect(viewer.get_by_text("Now", exact=False).first).to_be_visible()
        for attempt in range(2):
            admin.get_by_label("Rights note").fill("Authorized synthetic playback")
            admin.get_by_label("I confirm this stream is authorized.").check()
            admin.get_by_label("Retain a private replay excerpt for approval").check()
            admin.get_by_role("button", name="Schedule broadcast").click()
            path = admin.get_by_label("Publisher stream path").input_value()
            assert re.fullmatch(r"[0-9a-f-]{36}\?key=[A-Za-z0-9_-]{43}", path)
            identifier = path.split("?")[0]
            base = WEB + f"/live-api/broadcasts/{identifier}/"
            publish = command(path, 75)
            with subprocess.Popen(
                publish,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            ) as publisher:
                try:
                    try:
                        viewer.get_by_role("button", name="Watch " + name).click(
                            timeout=30000
                        )
                    except TimeoutError:
                        if attempt and publisher.poll() is not None:
                            out = publisher.communicate()[1].decode(errors="replace")
                            raise RuntimeError(
                                out.replace(path, "[redacted]")
                            ) from None
                        if attempt:
                            raise
                        expect(
                            viewer.get_by_role("listitem")
                            .filter(has_text=name)
                            .get_by_text("failed", exact=True)
                        ).to_be_visible()
                        admin.get_by_role("button", name="Refresh channels").click()
                        continue
                    video = viewer.locator("video")
                    viewer.wait_for_function(
                        "document.querySelector('video').readyState >= 2"
                    )
                    video.evaluate("(v)=>v.play()")
                    lines = viewer.request.get(base + "live.m3u8").text()
                    old = re.search(r"^part\d+\.ts$", lines, re.M)
                    assert (
                        old is not None
                        and viewer.request.get(base + old[0]).status == 200
                    )
                    viewer.wait_for_function(
                        "document.querySelector('video').currentTime > 8", timeout=24000
                    )
                    viewer.get_by_role("button", name="Pause", exact=True).click()
                    before = video.evaluate("(v)=>v.currentTime")
                    viewer.get_by_role("button", name="Rewind 10 seconds").click()
                    viewer.wait_for_function(
                        "(p)=>document.querySelector('video').currentTime<p-1",
                        arg=before,
                    )
                    viewer.get_by_role("button", name="Resume", exact=True).click()
                    viewer.wait_for_function("!document.querySelector('video').paused")
                    viewer.get_by_role("button", name="Go live", exact=True).click()
                    viewer.wait_for_function(
                        """v => document.querySelector('video').currentTime >= v-2""",
                        arg=before,
                    )
                    deadline = monotonic() + 35
                    while (
                        viewer.request.get(base + old[0]).status == 200
                        and monotonic() < deadline
                    ):
                        viewer.wait_for_timeout(500)
                    assert viewer.request.get(base + old[0]).status == 404
                    admin.get_by_role("button", name="Revoke and stop " + name).click()
                    expect(
                        viewer.get_by_text("This broadcast has ended", exact=False)
                    ).to_be_visible()
                    publisher.wait(timeout=10)
                    break
                finally:
                    if publisher.poll() is None:
                        publisher.kill()

        approval = admin.get_by_role("form", name="Approve replay for " + name)
        deadline = monotonic() + 12
        while not approval.count() and monotonic() < deadline:
            admin.get_by_role("button", name="Refresh channels").click()
            admin.wait_for_timeout(500)
        expect(approval).to_be_visible()
        playable = subprocess.check_output(
            [
                "docker",
                "exec",
                "streamx-p43-test-postgres-1",
                "psql",
                "-U",
                "streamx",
                "-d",
                "streamx",
                "-Atc",
                "SELECT p.id FROM playables p JOIN titles t ON t.id=p.movie_id "
                "WHERE t.slug='the-last-monsoon'",
            ],
            text=True,
            timeout=10,
        ).strip()
        assert re.fullmatch(r"[0-9a-f-]{36}", playable)
        approval.get_by_label("VOD playable ID").fill(playable)
        approval.get_by_label("Replay rights holder").fill("Synthetic owner")
        approval.get_by_label("Replay license").fill("Test license")
        approval.get_by_label("Replay origin").fill("FFmpeg synthetic source")
        approval.get_by_label("I confirm rights to publish this as VOD.").check()
        approval.get_by_role("button", name="Approve and queue replay").click()
        expect(admin.get_by_text("Replay queued", exact=False)).to_be_visible()
        viewer.goto(WEB + "/movies/the-last-monsoon")
        deadline = monotonic() + 20
        while (
            not viewer.get_by_role("link", name="Play title").count()
            and monotonic() < deadline
        ):
            viewer.wait_for_timeout(500)
            viewer.reload()
        viewer.get_by_role("link", name="Play title").click()
        with viewer.expect_response(
            lambda response: response.request.method == "POST"
            and urlsplit(response.url).path.rstrip("/") == "/playback-api"
        ) as playback:
            viewer.get_by_role("button", name="Start playback").click()
        playback_id = playback.value.json()["id"]
        assert re.fullmatch(r"[0-9a-f-]{36}", playback_id)
        viewer.wait_for_function("document.querySelector('video')?.readyState >= 2")
        viewer.locator("video").evaluate("(v)=>v.play()")
        viewer.wait_for_function("document.querySelector('video').currentTime > .3")
        replay_played = subprocess.check_output(
            [
                "docker",
                "exec",
                "streamx-p43-test-postgres-1",
                "psql",
                "-U",
                "streamx",
                "-d",
                "streamx",
                "-Atc",
                "SELECT EXISTS (SELECT 1 FROM live_broadcasts b "
                "JOIN media_jobs j ON j.id=b.replay_job_id "
                "JOIN playback_sessions s ON s.source_id=j.source_id "
                f"WHERE b.id='{identifier}' AND s.id='{playback_id}' "
                "AND j.status='succeeded')",
            ],
            text=True,
            timeout=10,
        ).strip()
        assert replay_played == "t"
        admin.get_by_label("Rights note").fill("Authorized synthetic restart")
        admin.get_by_label("I confirm this stream is authorized.").check()
        admin.get_by_label("Retain a private replay excerpt for approval").uncheck()
        admin.get_by_role("button", name="Schedule broadcast").click()
        replacement = admin.get_by_label("Publisher stream path").input_value()
        assert replacement.split("?")[0] != identifier
        viewer.goto(WEB + "/live-tv")
        started = monotonic()
        with subprocess.Popen(
            command(replacement, 30),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as publisher:
            try:
                viewer.get_by_role("button", name="Watch " + name).click(timeout=30000)
                restarted = viewer.locator("video")
                viewer.wait_for_function(
                    "document.querySelector('video')?.readyState >= 2"
                )
                restarted.evaluate("(v)=>v.play()")
                viewer.wait_for_function(
                    "document.querySelector('video').currentTime > .3"
                )
                assert viewer.request.get(base + "live.m3u8").status == 404
                print(
                    f"Replacement broadcast reached playback in {monotonic() - started:.2f}s"
                )
                publisher.kill()
                publisher.wait(timeout=5)
                expect(
                    viewer.get_by_text("This broadcast has ended", exact=False)
                ).to_be_visible(timeout=25000)
            finally:
                if publisher.poll() is None:
                    publisher.kill()
        print(
            "Chromium guide, pause/rewind/resume, live edge, expired segment, interruption and approved VOD replay passed"
        )
        browser.close()


if __name__ == "__main__":
    run()
