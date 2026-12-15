"""Capture concurrent dashboard screenshots and encode a silent side-by-side demo."""

import asyncio
from pathlib import Path
from shutil import which
from subprocess import run
from tempfile import TemporaryDirectory
from time import monotonic
from playwright.async_api import async_playwright, expect
from party_test_server import running


async def record(folder: Path) -> None:
    with running() as (url, _):
        async with async_playwright() as p:
            browser = await p.chromium.launch(executable_path=which("chromium"))
            a, b = [
                await browser.new_page(viewport={"width": 1024, "height": 780})
                for _ in range(2)
            ]
            await asyncio.gather(a.goto(url), b.goto(url + "/?engine=hlsjs"))
            await a.click("#create")
            await expect(a.locator("#role")).to_have_text("Host")
            await b.fill("#code", await a.inner_text("#room"))
            await b.click("#join")
            await expect(b.locator("#role")).to_have_text("Guest")
            await b.wait_for_timeout(800)
            start = monotonic()
            times = []
            actions = [(0.5, "play"), (3.5, "seek"), (6, "play"), (8, "play")]
            while (elapsed := monotonic() - start) < 11:
                if actions and elapsed >= actions[0][0]:
                    _, control = actions.pop(0)
                    if control == "seek":
                        await a.locator("#seek").evaluate(
                            "s=>{s.value=32;s.dispatchEvent(new Event('change'))}"
                        )
                    else:
                        await a.click("#play")
                times.append(monotonic())
                await asyncio.gather(
                    *(
                        page.screenshot(
                            path=folder / f"{label}{len(times)}.jpg", quality=86
                        )
                        for page, label in [(a, "a"), (b, "b")]
                    )
                )
                await asyncio.sleep(max(0, 0.1 - (monotonic() - times[-1])))
            assert (
                await a.inner_text("#revision")
                == await b.inner_text("#revision")
                == "4"
            )
            await browser.close()
    for label in ("a", "b"):
        lines = []
        for index, stamp in enumerate(times, 1):
            duration = times[index] - stamp if index < len(times) else 0.1
            lines.extend([f"file {label}{index}.jpg", f"duration {duration:.6f}"])
        (folder / f"{label}.txt").write_text("\n".join(lines) + "\n", encoding="ascii")
    print(len(times), "paired dashboard captures")


if __name__ == "__main__":
    output = Path(__file__).resolve().parent / "evidence" / "watch-party.mp4"
    output.parent.mkdir(exist_ok=True)
    with TemporaryDirectory() as temp:
        path = Path(temp)
        asyncio.run(record(path))
        run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-y",
                "-f",
                "concat",
                "-i",
                "a.txt",
                "-f",
                "concat",
                "-i",
                "b.txt",
                "-filter_complex",
                "hstack=inputs=2,fps=20",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(output),
            ],
            cwd=path,
            check=True,
            timeout=60,
        )
