"""Two isolated Chromium contexts. Capture a timed, silent side-by-side demo."""

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.request import urlopen

import psutil  # type: ignore[import-untyped]
from playwright.sync_api import Page, Response, Route, sync_playwright

from lab_server import running

OUT = Path("evidence")
OUT.mkdir(exist_ok=True)


def snapshot(page: Page) -> dict[str, Any]:
    return dict(
        page.evaluate(
            """()=>({...metrics(),frame:window.presented,playingAt,attached,session,retries,paused:video.paused,history:info?.history})"""
        )
    )


def main() -> None:
    with (
        tempfile.TemporaryDirectory() as temp,
        running() as (url, server),
        sync_playwright() as pw,
    ):
        folder = Path(temp)
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        traffic: list[dict[str, Any]] = []
        held: list[Route] = []

        def new(label: str) -> Page:
            page = browser.new_page(viewport={"width": 1120, "height": 960})
            page.set_default_timeout(6000)

            def observe(r: Response) -> None:
                if "/media/" in r.url:
                    traffic.append(
                        dict(
                            viewer=label,
                            t=round(time.monotonic() - start, 3),
                            path=r.url.split("/")[-1],
                            status=r.status,
                        )
                    )

            page.on("response", observe)
            return page

        def load(page: Page) -> None:
            page.goto(url)
            page.evaluate("""()=>{function record(t,f){
    const fragment=window.Hls && hls?.latestLevelDetails?.fragments.find(x=>f.mediaTime>=x.start && f.mediaTime<x.start+x.duration);
    window.presented={epoch:(performance.timeOrigin+f.expectedDisplayTime)/1000,media:f.mediaTime,sn:fragment?.sn,start:fragment?.start};
    video.requestVideoFrameCallback(record);
   }video.requestVideoFrameCallback(record)}""")

        def read(path: str) -> str:
            with urlopen(url + path, timeout=4) as res:
                return bytes(res.read()).decode()

        def info() -> dict[str, Any]:
            return dict(json.loads(read("/diagnostics")))

        a, b = new("A"), new("B")
        start = time.monotonic()
        load(a)

        times: list[float] = []
        samples: list[dict[str, Any]] = []
        evidence: dict[str, Any] = {
            "requests": traffic,
            "samples": samples,
            "playlists": [],
        }

        def until(end: float) -> None:
            while time.monotonic() - start < end:
                times.append(time.monotonic() - start)
                for label, page in zip("ab", (a, b)):
                    page.screenshot(
                        path=folder / f"{label}{len(times)}.jpg",
                        quality=87,
                        timeout=4000,
                    )
                a.wait_for_timeout(35)

        start = time.monotonic()
        a.click("#start")
        until(5)
        d = info()
        assert d["state"] == "online", d
        old = d["session"]
        worker = psutil.Process(d["workers"]["publisher"]["pid"])
        ingest = psutil.Process(d["workers"]["ingest"]["pid"])
        assert worker.ppid() == ingest.ppid() == psutil.Process().pid
        for proc in (worker, ingest):
            c = next(
                c for c in proc.net_connections("tcp") if c.status == "ESTABLISHED"
            )
            assert c.laddr.ip == c.raddr.ip == "127.0.0.1" and d["port"] in (
                c.laddr.port,
                c.raddr.port,
            )
            evidence[proc.name() + str(proc.pid)] = [c.laddr, c.raddr, c.status]
        load(b)
        until(10)

        def manifest() -> None:
            evidence["playlists"].append(read(f"/media/{old}/live.m3u8"))

        manifest()
        for step in range(11, 19):
            until(step)
            row = snapshot(a)
            row["diagnostics"] = info()["history"]
            samples.append(row)
        manifest()
        print("sample", samples[-1]["frame"], flush=True)
        for page in (a, b):
            state = snapshot(page)
            assert (
                state["position"] > 1 and not state["paused"] and state["edge"] > 0
            ), state
        assert all(
            abs(row["edge"] - row["position"] - row["gap"]) < 0.001 for row in samples
        )
        assert samples[-1]["edge"] > samples[0]["edge"]
        b.route("**/*.ts", lambda route: held.append(route))
        before = snapshot(a)
        until(24)
        after = snapshot(a)
        assert held and after["position"] > before["position"] + 3
        evidence["delay"] = [
            before["position"],
            after["position"],
            snapshot(b)["position"],
            len(held),
        ]
        for route in held:
            route.continue_()
        b.unroute("**/*.ts")
        a.click("#go")
        until(26)
        evidence["go"] = snapshot(a)["gap"]
        assert 0 < evidence["go"] < 6
        assert snapshot(b)["position"] > evidence["delay"][2]
        manifest()
        for label, page in zip("ab", (a, b)):
            page.screenshot(path=OUT / f"viewer-{label}.png", full_page=True)
        a.set_viewport_size({"width": 1600, "height": 1200})
        a.screenshot(path=OUT / "progression.png", full_page=True)
        a.set_viewport_size({"width": 1120, "height": 960})
        worker.kill()
        until(29)
        evidence["failure"] = info()
        assert info()["state"] == "failed" and not ingest.is_running()
        assert all(page.inner_text("#status") == "FAILED" for page in (a, b))
        a.click("#restart")
        until(41)
        final = info()
        evidence["recovered"] = final
        for page in (a, b):
            m = snapshot(page)
            assert (
                m["session"] == final["session"] != old
                and m["position"] > 1
                and not m["paused"]
            ), m
        for label in ("A", "B"):
            paths = [
                x["path"]
                for x in traffic
                if x["viewer"] == label and x["status"] == 200
            ]
            assert paths.count("live.m3u8") >= 4 and len(set(paths)) >= 5
        assert after["history"][-1]["sequence"] > 0
        for label, page in zip(("diagnostics", "recovery"), (a, b)):
            page.set_viewport_size({"width": 1600, "height": 1220})
            if label == "diagnostics":
                page.click("summary")
            page.screenshot(path=OUT / f"{label}.png", full_page=True)
        for label, page in zip("ab", (a, b)):
            page.screenshot(path=OUT / f"hd-{label}.png", full_page=True)
        a.click("#stop")
        a.wait_for_timeout(1000)
        assert info()["state"] == "offline" and all(
            not psutil.pid_exists(j["pid"]) for j in final["workers"].values()
        )
        browser.close()
        (OUT / "browser.json").write_text(json.dumps(evidence, indent=2))
        for label in "ab":
            (folder / f"{label}.txt").write_text(
                "".join(
                    f"file {label}{i}.jpg\nduration {y - x:.6f}\n"
                    for i, (x, y) in enumerate(zip(times, times[1:] + [41]), 1)
                )
            )
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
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
                "hstack=inputs=2,drawbox=x=1120:y=0:w=1120:h=960:color=0x091220:t=fill:enable='lt(t,5)',drawtext=text='Viewer B joins at 5 seconds':fontsize=32:fontcolor=white:x=1680-tw/2:y=460:enable='lt(t,5)',tpad=stop_mode=clone:stop_duration=1,fps=20",
                "-t",
                "41",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-threads",
                "3",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str((OUT / "live.mp4").resolve()),
            ],
            cwd=temp,
            env={**os.environ, "XDG_CACHE_HOME": temp},
            timeout=90,
            check=True,
        )
        print("PASS", len(times), "captures", len(traffic), "responses")


if __name__ == "__main__":
    main()
