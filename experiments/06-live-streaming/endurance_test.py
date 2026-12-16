"""Run against an idle local live_app, stop the feed even on assertion failure."""

import json
import shutil
from pathlib import Path
from typing import Any
from urllib.request import urlopen

import psutil  # type: ignore[import-untyped]
from playwright.sync_api import sync_playwright

URL = "http://127.0.0.1:8060"
OUT = Path("evidence")
OUT.mkdir(exist_ok=True)


def info() -> dict[str, Any]:
    with urlopen(URL + "/diagnostics", timeout=4) as r:
        return dict(json.load(r))


if __name__ == "__main__":
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page()
        page.goto(URL)
        assert info()["state"] in ("offline", "failed")
        events = []
        page.on(
            "console",
            lambda msg: events.append(msg.text)
            if msg.text.startswith("media:")
            else None,
        )
        page.evaluate(
            """()=>{for(const type of ['playing','waiting','stalled','error','emptied'])video.addEventListener(type,()=>console.log('media:'+performance.now()+' '+type))}"""
        )
        page.click("#start")
        try:
            d = info()
            jobs = [psutil.Process(w["pid"]) for w in d["workers"].values()]
            for job in jobs:
                job.cpu_percent()
            rows = []
            for i in range(305):
                page.wait_for_timeout(1000)
                d = info()
                assert d["state"] in ("starting", "online"), d
                m = page.evaluate(
                    "({...metrics(),retries,frames:video.getVideoPlaybackQuality().totalVideoFrames})"
                )
                rows.append(
                    dict(
                        time=d["uptime"],
                        bytes=d["bytes"],
                        retained=d["retained"],
                        latest=d["history"][-1] if d["history"] else None,
                        cpu=sum(j.cpu_percent() for j in jobs),
                        rss=sum(j.memory_info().rss for j in jobs),
                        **m,
                    )
                )
                if i % 15 == 0:
                    print(rows[-1], flush=True)
                if d["uptime"] >= 300:
                    break
            (OUT / "endurance.json").write_text(
                json.dumps(dict(rows=rows, events=events), indent=2)
            )
            assert (
                d["uptime"] >= 300
                and rows[-1]["frames"] > 100
                and max(r["retained"] for r in rows) <= 10
            )
        finally:
            page.click("#stop")
            browser.close()
