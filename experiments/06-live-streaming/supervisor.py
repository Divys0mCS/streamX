import os
import secrets
import socket
import subprocess
import tempfile
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

import psutil  # type: ignore[import-untyped]

from pipeline import commands, parse

ROOT = Path(__file__).resolve().parent


class Live:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.jobs: dict[str, subprocess.Popen[bytes]] = {}
        self.logs: deque[str] = deque(maxlen=24)
        self.frames: dict[int, float] = {}
        self.timings: deque[dict[str, Any]] = deque(maxlen=16)
        self.readers: list[threading.Thread] = []
        self.session = ""
        self.state = "offline"
        self.folder: tempfile.TemporaryDirectory[str] | None = None
        self.started = self.last = self.elapsed = 0.0
        self.port = 0
        self.path: Path
        self.last_action = -10.0
        self.stop_event = threading.Event()
        self.monitor = threading.Thread(target=self.watch, daemon=True)

    def launch(self, key: str, args: list[str]) -> None:
        proc = subprocess.Popen(
            args,
            env={**os.environ, "XDG_CACHE_HOME": str(self.path)},
            cwd=self.path,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        self.jobs[key] = proc

        def drain() -> None:
            assert proc.stderr
            pending: dict[int, float] = {}
            with proc.stderr:
                for raw in iter(proc.stderr.readline, b""):
                    now = time.time()
                    line = raw.decode(errors="replace").strip()
                    parts = line.split()
                    if (
                        len(parts) == 2
                        and parts[0] in ("input", "output")
                        and parts[1].isdigit()
                    ):
                        n = int(parts[1])
                        if parts[0] == "input":
                            if len(pending) > 120:
                                pending.clear()
                            pending[n] = now
                            if n % (2 * self.fps) == 0:
                                self.frames[n // (2 * self.fps)] = now
                                if len(self.frames) > 24:
                                    del self.frames[min(self.frames)]
                        elif n in pending:
                            self.encode_ms = (now - pending.pop(n)) * 1000
                    else:
                        self.logs.append(key + " " + line[:200])

        thread = threading.Thread(target=drain, daemon=True)
        self.readers.append(thread)
        thread.start()

    def start(self, width: int = 640, height: int = 360, fps: int = 24) -> None:
        with self.lock:
            self.stop()
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                self.port = sock.getsockname()[1]
            receiver, publisher = commands(self.port, width, height, fps)
            self.fps = fps
            self.encode_ms = 0.0
            self.frames.clear()
            self.timings.clear()
            self.jobs.clear()
            self.session = secrets.token_hex(12)
            self.folder = tempfile.TemporaryDirectory(dir=ROOT, prefix="live-")
            self.path = Path(self.folder.name)
            self.started = self.last = time.monotonic()
            self.state = "starting"
            try:
                self.launch("ingest", receiver)
                proc = psutil.Process(self.jobs["ingest"].pid)
                for _ in range(100):
                    if any(
                        c.status == "LISTEN" and c.laddr == ("127.0.0.1", self.port)
                        for c in proc.net_connections("tcp")
                    ):
                        break
                    time.sleep(0.02)
                else:
                    raise RuntimeError("RTMP listener unavailable")
                self.launch("publisher", publisher)
            except Exception:
                self.stop("failed")
                raise

    def stop(self, state: str = "offline") -> None:
        with self.lock:
            if self.folder:
                self.elapsed = time.monotonic() - self.started
            self.state = state
            for proc in reversed(self.jobs.values()):
                if proc.poll() is None:
                    try:
                        assert proc.stdin
                        proc.stdin.write(b"q")
                        proc.stdin.flush()
                    except OSError:
                        pass
                    try:
                        proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=3)
                if proc.stdin:
                    try:
                        proc.stdin.close()
                    except OSError:
                        pass
            for reader in self.readers:
                reader.join(1)
            self.readers.clear()
            if self.folder:
                self.folder.cleanup()
                self.folder = None

    def watch(self) -> None:
        while not self.stop_event.wait(0.1):
            with self.lock:
                if not self.folder:
                    continue
                try:
                    if (
                        any(p.poll() is not None for p in self.jobs.values())
                        or time.monotonic() - self.last > 10
                    ):
                        raise RuntimeError("Worker exited or playlist stalled")
                    # Fail closed if deletion ever stops working.
                    if len(list(self.path.glob("*.ts"))) > 12:
                        raise RuntimeError("Retention limit exceeded")
                    playlist = self.path / "live.m3u8"
                    if not playlist.exists():
                        continue
                    text = playlist.read_text()
                    seq, names = parse(text)
                    count = seq + len(names)
                    if self.timings and count == self.timings[-1]["total"]:
                        continue
                    if self.timings and count < self.timings[-1]["total"]:
                        raise ValueError("Sequence regressed")
                    end = (self.path / names[-1]).stat().st_mtime
                    self.timings.append(
                        dict(
                            total=count,
                            sequence=seq,
                            latest=names[-1],
                            segments=len(names),
                            source=self.frames.get(count - 1),
                            completed=end,
                            published=playlist.stat().st_mtime,
                            encode_ms=self.encode_ms,
                        )
                    )
                    self.last = time.monotonic()
                    self.state = "online"
                except (OSError, ValueError, RuntimeError) as exc:
                    self.logs.append(str(exc)[:160])
                    self.stop("failed")

    def info(self) -> dict[str, Any]:
        with self.lock:
            sizes = []
            if self.folder:
                for file in self.path.iterdir():
                    try:
                        sizes.append((file.suffix, file.stat().st_size))
                    except FileNotFoundError:
                        pass
            return dict(
                session=self.session,
                state=self.state,
                uptime=round(
                    time.monotonic() - self.started if self.folder else self.elapsed, 2
                ),
                port=self.port,
                workers={
                    k: dict(pid=p.pid, exit=p.poll()) for k, p in self.jobs.items()
                },
                history=list(self.timings),
                bytes=sum(n for _, n in sizes),
                retained=sum(ext == ".ts" for ext, _ in sizes),
                logs=list(self.logs.copy()),
            )
