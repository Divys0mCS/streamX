"""Exercise a local admin server with a mocked TMDB and disposable PostgreSQL."""

import os
import shutil
from pathlib import Path
from urllib.parse import urlsplit

import psycopg
from hls_browser import WEB, account, sign_in
from playwright.sync_api import Page, expect, sync_playwright


def run() -> None:
    database = os.environ["STREAMX_INGEST_BROWSER_DATABASE_URL"]
    parsed = urlsplit(database)
    assert parsed.hostname in {"localhost", "127.0.0.1"} and parsed.path.endswith(
        "_test"
    )
    media = Path(os.environ["STREAMX_INGEST_BROWSER_MP4"])
    directory = os.getenv("STREAMX_INGEST_EVIDENCE")
    output = Path(directory) if directory else None
    if output:
        output.mkdir(parents=True, exist_ok=True)

    def screenshot(page: Page, name: str) -> None:
        if output:
            page.screenshot(path=output / (name + ".png"))

    with sync_playwright() as tools:
        browser = tools.chromium.launch(executable_path=shutil.which("chromium"))
        operator = browser.new_page(viewport={"width": 1440, "height": 960})
        guest = browser.new_page()
        guest.goto(WEB + "/admin")
        expect(guest.get_by_text("Sign in as an administrator")).to_be_visible()
        viewer = account(guest)
        sign_in(guest, viewer)
        guest.goto(WEB + "/admin")
        expect(guest.get_by_text("Administrator access required.")).to_be_visible()
        assert guest.request.get(WEB + "/admin-api/inventory").status == 403
        credentials = account(operator)
        with psycopg.connect(database) as connection:
            connection.execute(
                "UPDATE users SET role = 'admin' WHERE email = %s", (credentials[0],)
            )
        sign_in(operator, credentials)
        operator.goto(WEB + "/admin")
        expect(
            operator.get_by_role("heading", name="Catalogue inventory")
        ).to_be_visible()
        operator.get_by_label("Title search").fill("Mock metadata")
        operator.get_by_role("button", name="Find titles").click()
        expect(operator.get_by_text("Mock metadata title", exact=False)).to_be_visible()
        operator.get_by_label("Import industry").select_option("bollywood")
        operator.get_by_label("Provider region").fill("IN")
        screenshot(operator, "metadata-import")
        operator.get_by_role("button", name="Import", exact=True).click()
        expect(
            operator.get_by_role("heading", name="Manage Mock metadata title")
        ).to_be_visible()
        public = WEB + "/movies/tmdb-movie-101"
        guest.goto(public)
        expect(guest.get_by_text("This page could not be found.")).to_be_visible()
        operator.get_by_role("checkbox", name="Published").check()
        operator.get_by_role("button", name="Save catalogue changes").click()
        expect(operator.get_by_text("Catalogue changes saved.")).to_be_visible()
        guest.goto(public)
        expect(guest.get_by_text("Playback unavailable.", exact=False)).to_be_visible()
        operator.get_by_label("MP4", exact=True).set_input_files(media)
        operator.get_by_label("Rights holder").fill("Synthetic test")
        operator.get_by_label("License", exact=True).fill("Self-owned demonstration")
        operator.get_by_label("Origin").fill("FFmpeg test pattern")
        operator.get_by_role(
            "checkbox", name="I confirm authorization for playback"
        ).check()
        operator.get_by_role("button", name="Queue validation").click()
        expect(operator.get_by_text("Upload queued for validation.")).to_be_visible()
        expect(
            operator.get_by_role("region", name="Media jobs")
            .get_by_text("succeeded", exact=False)
            .first
        ).to_be_visible(timeout=30000)
        operator.get_by_role("button", name="Refresh selected sources").click()
        expect(
            operator.get_by_text("local_mp4 · local · ready", exact=False)
        ).to_be_visible()
        screenshot(operator, "content-management")
        guest.goto(public)
        expect(guest.get_by_role("link", name="Play title")).to_be_visible()
        expect(guest.get_by_text("Demo Actor", exact=False)).to_be_visible()
        screenshot(guest, "published-catalogue")
        operator.get_by_role("button", name="Revoke source").click()
        expect(operator.get_by_text("Source revoked.")).to_be_visible()
        guest.reload()
        expect(guest.get_by_text("Playback unavailable.", exact=False)).to_be_visible()
        operator.get_by_label("MP4", exact=True).set_input_files(
            {"name": "invalid.mp4", "mimeType": "video/mp4", "buffer": b"not an MP4"}
        )
        operator.get_by_role("button", name="Queue validation").click()
        retry = operator.get_by_role("button", name="Retry job")
        expect(retry).to_be_visible(timeout=20000)
        retry.click()
        expect(operator.get_by_text("Job queued for retry.")).to_be_visible()
        discard = operator.get_by_role("button", name="Discard failed job")
        expect(discard).to_be_visible(timeout=20000)
        discard.click()
        expect(operator.get_by_text("Job cancelled.")).to_be_visible()
        browser.close()
    print(
        "Admin authorization, mocked import, publication, upload and revocation passed."
    )


if __name__ == "__main__":
    run()
