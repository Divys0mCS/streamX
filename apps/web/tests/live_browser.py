"""Publish a synthetic RTMP stream and play protected HLS in Chromium."""

import re
import secrets
import shutil
import subprocess
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import urlsplit

from hls_browser import WEB, account, sign_in
from playwright.sync_api import expect, sync_playwright


def command(path: str, duration: int = 36) -> list[str]:
    return [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-re",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=640x360:rate=24",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:sample_rate=48000",
        "-t",
        str(duration),
        "-c:v",
        "libx264",
        "-threads",
        "2",
        "-preset",
        "ultrafast",
        "-tune",
        "zerolatency",
        "-g",
        "48",
        "-c:a",
        "aac",
        "-f",
        "flv",
        "rtmp://127.0.0.1:11935/live/" + path,
    ]


def run() -> None:
    assert urlsplit(WEB).hostname == "127.0.0.1"
    with sync_playwright() as tools:
        browser = tools.chromium.launch(
            executable_path=shutil.which("chromium"),
            args=["--autoplay-policy=no-user-gesture-required"],
        )
        admin = browser.new_page()
        viewer = browser.new_page()
        anonymous = browser.new_page()
        credentials = account(admin)
        subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                "streamx-p41-test-postgres-1",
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
        admin.goto(WEB + "/admin/live")
        suffix = secrets.token_hex(3)
        name = "Synthetic Live " + suffix
        admin.get_by_label("Channel name").fill(name)
        admin.get_by_label("Channel slug").fill("synthetic-live-" + suffix)
        admin.get_by_label("Published in Live TV").check()
        admin.get_by_role("button", name="Save channel").click()
        expect(admin.get_by_text("Channel saved.")).to_be_visible()
        admin.get_by_label("Rights note").fill("Authorized synthetic FFmpeg pattern")
        admin.get_by_label("I confirm this stream is authorized.").check()
        admin.get_by_role("button", name="Schedule broadcast").click()
        path = admin.get_by_label("Publisher stream path").input_value()
        identifier = path.split("?")[0]
        assert re.fullmatch(r"[0-9a-f-]{36}\?key=[A-Za-z0-9_-]{43}", path)
        denied = subprocess.run(
            command(identifier + "?key=" + "x" * 43, 2),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
        )
        assert denied.returncode != 0
        manifest = WEB + f"/live-api/broadcasts/{identifier}/live.m3u8"
        assert anonymous.request.get(manifest).status == 401
        assert viewer.request.get(manifest).status == 404
        start = monotonic()
        with subprocess.Popen(
            command(path), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ) as publisher:
            try:
                viewer.goto(WEB + "/live-tv")
                viewer.get_by_role("button", name="Watch " + name).click(timeout=25000)
                video = viewer.get_by_label("Live HLS player")
                expect(video).to_be_visible()
                assert viewer.request.get(manifest).status == 200
                try:
                    viewer.wait_for_function(
                        "document.querySelector('video')?.readyState >= 2",
                        timeout=15000,
                    )
                    video.evaluate("(video) => video.play()")
                except Exception:
                    print(
                        "Live player state:",
                        video.evaluate(
                            "(v)=>({ready:v.readyState,network:v.networkState,error:v.error?.code})"
                        ),
                    )
                    print(
                        "Live player status:",
                        viewer.get_by_role("status").all_text_contents(),
                    )
                    raise
                viewer.wait_for_function(
                    "document.querySelector('video')?.currentTime > .2", timeout=15000
                )
                startup = round((monotonic() - start) * 1000)
                admin.get_by_role("button", name="Revoke and stop " + name).click()
                expect(admin.get_by_text("Broadcast stopped.")).to_be_visible()
                assert viewer.request.get(manifest).status == 404
                publisher.wait(timeout=10)
            finally:
                if publisher.poll() is None:
                    publisher.kill()
        root_marker = Path("/workspace/scratch/streamx-p41-current")
        if root_marker.exists():
            folder = (
                Path(root_marker.read_text()) / "live" / identifier.replace("-", "")
            )
            deadline = monotonic() + 5
            while folder.exists() and monotonic() < deadline:
                sleep(0.1)
            assert not folder.exists()
        print(
            f"Chromium played protected HLS in {startup} ms from publisher launch; invalid key rejected; revocation stopped the publisher and removed output"
        )
        browser.close()


if __name__ == "__main__":
    run()
