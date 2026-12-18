"""Supervise the private RTMP relay and one bounded FFmpeg process."""

import logging
import os
import re
import shutil
import signal
import subprocess
from contextlib import suppress
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from time import monotonic
from secrets import compare_digest, token_urlsafe
from tempfile import TemporaryDirectory
from threading import Event, Thread
from urllib.error import URLError
from urllib.parse import parse_qs
from urllib.request import urlopen
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from ..auth.routes import now
from ..db.session import engine_for
from ..jobs import models as job_models  # noqa: F401  (broadcast replay foreign key)
from ..media import models as media_models  # noqa: F401  (job source foreign key)
from .models import Broadcast
from .replay import REPLAY_AGE, archive_path, capture, reconcile
from .service import claim, dvr_limits, finish, live_root, ready

logger = logging.getLogger("streamx.live")
MAX_DURATION = timedelta(hours=1)
STARTUP = timedelta(seconds=25)
INPUT_IDLE = 16
RELAY_CONTROL = 8191
CALLBACK = 8190


def nginx_config(port: int) -> str:
    return f"""
load_module /usr/lib/nginx/modules/ngx_rtmp_module.so;
daemon off;
master_process off;
pid nginx.pid;
error_log /dev/null crit;
events {{ worker_connections 64; }}
rtmp {{
  access_log off;
  server {{
    listen {port};
    chunk_size 4096;
    max_message 1M;
    ping 10s;
    ping_timeout 10s;
    application live {{
      live on;
      wait_video on;
      wait_key on;
      record off;
      drop_idle_publisher 12s;
      on_publish http://127.0.0.1:{CALLBACK}/publish;
      on_play http://127.0.0.1:{CALLBACK}/play;
      allow play 127.0.0.1;
      deny play all;
    }}
  }}
}}
http {{
  access_log off;
  client_body_temp_path body;
  proxy_temp_path proxy;
  fastcgi_temp_path fastcgi;
  uwsgi_temp_path uwsgi;
  scgi_temp_path scgi;
  server {{
    listen 127.0.0.1:{RELAY_CONTROL};
    location /control {{ rtmp_control drop; }}
  }}
}}
"""


def encoder(
    port: int, identifier: UUID, access: str, adaptive: bool = False
) -> list[str]:
    # Phase 0.6 cadence and sliding window, with bounded transcoding instead of copying.
    command = [
        "ffmpeg",
        "-hide_banner",
        "-nostdin",
        "-loglevel",
        "error",
        "-max_alloc",
        str(32 * 1024 * 1024),
        "-protocol_whitelist",
        "rtmp,tcp",
        "-rw_timeout",
        "12000000",
        "-probesize",
        "1048576",
        "-analyzeduration",
        "2000000",
        "-threads",
        "2",
        "-f",
        "flv",
        "-i",
        f"rtmp://127.0.0.1:{port}/live/{identifier}?internal={access}",
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-sn",
        "-dn",
        "-filter_threads",
        "1",
        "-vf",
        "scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2,setsar=1",
        "-r",
        "24",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-tune",
        "zerolatency",
        "-threads",
        "2",
        "-pix_fmt",
        "yuv420p",
        "-g",
        "48",
        "-keyint_min",
        "48",
        "-sc_threshold",
        "0",
        "-flags:v",
        "+cgop",
        "-b:v",
        "750k",
        "-maxrate",
        "1000k",
        "-bufsize",
        "1500k",
        "-c:a",
        "aac",
        "-ac",
        "2",
        "-ar",
        "48000",
        "-b:a",
        "96k",
        "-t",
        "3600",
        "-f",
        "hls",
        "-hls_time",
        "2",
        "-hls_list_size",
        str(dvr_limits(adaptive)[0]),
        "-hls_delete_threshold",
        "3",
        "-hls_flags",
        "delete_segments+independent_segments+temp_file+omit_endlist+program_date_time",
        "-hls_segment_filename",
        "part%d.ts",
        "live.m3u8",
    ]

    if not adaptive:
        return command
    mapping = command.index("-map")
    rate = command.index("-r")
    command[mapping:rate] = [
        "-filter_complex_threads",
        "1",
        "-sn",
        "-dn",
        "-filter_complex",
        "[0:v]fps=24,split=2[low][high];"
        "[low]scale=426:240:force_original_aspect_ratio=decrease,pad=426:240:(ow-iw)/2:(oh-ih)/2,setsar=1[v0];"
        "[high]scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2,setsar=1[v1]",
        "-map",
        "[v0]",
        "-map",
        "0:a:0",
        "-map",
        "[v1]",
        "-map",
        "0:a:0",
    ]
    bitrate = command.index("-b:v")
    command[bitrate : bitrate + 6] = [
        "-b:v:0",
        "320k",
        "-maxrate:v:0",
        "420k",
        "-bufsize:v:0",
        "640k",
        "-b:v:1",
        "750k",
        "-maxrate:v:1",
        "1000k",
        "-bufsize:v:1",
        "1500k",
    ]
    command[-3:] = [
        "-master_pl_name",
        "live.m3u8",
        "-var_stream_map",
        "v:0,a:0 v:1,a:1",
        "-hls_segment_filename",
        "v%v-part%d.ts",
        "v%v.m3u8",
    ]
    return command


def notifier(
    factory: sessionmaker[Session], access: str
) -> type[BaseHTTPRequestHandler]:
    class Notify(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            pass

        def do_POST(self) -> None:
            self.connection.settimeout(3)
            status = 403
            try:
                size = int(self.headers.get("content-length", ""))
                if not 1 <= size <= 2048:
                    raise ValueError("Invalid callback length")
                fields = parse_qs(
                    self.rfile.read(size).decode("ascii"), max_num_fields=24
                )
                identifier = UUID(fields["name"][0])
                if fields["app"] != ["live"] or str(identifier) != fields["name"][0]:
                    raise ValueError("Invalid broadcast name")
                if self.path == "/publish":
                    with factory.begin() as db:
                        accepted = claim(db, identifier, fields["key"][0])
                    if accepted:
                        status = 204
                elif self.path == "/play" and compare_digest(
                    fields["internal"][0], access
                ):
                    status = 204
            except SQLAlchemyError as error:
                logger.warning(
                    "RTMP authorization database failure: %s", type(error).__name__
                )
            except (KeyError, IndexError, ValueError, OSError):
                pass
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

    return Notify


def spawn(arguments: list[str], folder: Path) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        arguments,
        cwd=folder,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def terminate(child: subprocess.Popen[bytes]) -> None:
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=3)


def drop(identifier: UUID) -> None:
    try:
        with urlopen(
            f"http://127.0.0.1:{RELAY_CONTROL}/control/drop/publisher?app=live&name={identifier}",
            timeout=1,
        ):
            pass
    except (OSError, URLError):
        pass


def output_size(directory: Path) -> int:
    total = 0
    for path in directory.iterdir():
        with suppress(FileNotFoundError):
            total += path.stat().st_size
    return total


def supervise(
    factory: sessionmaker[Session],
    root: Path,
    port: int,
    access: str,
    relay: subprocess.Popen[bytes],
    stopping: Event,
) -> None:
    adaptive = os.getenv("STREAMX_LIVE_ADAPTIVE", "0") == "1"
    _, storage_limit = dvr_limits(adaptive)
    current: UUID | None = None
    child: subprocess.Popen[bytes] | None = None
    attempts = 0
    last_cleanup = monotonic()
    try:
        while not stopping.wait(0.4):
            if monotonic() - last_cleanup >= 60:
                reconcile(factory, root)
                last_cleanup = monotonic()
            if relay.poll() is not None:
                raise RuntimeError("RTMP relay stopped")
            if current is not None and child is not None:
                directory = root / current.hex
                alive = child.poll() is None
                stamp = now()
                keep_replay = False
                with factory.begin() as db:
                    row = db.get(Broadcast, current, with_for_update=True)
                    if (
                        row is not None
                        and row.status in ("scheduled", "live")
                        and row.claimed_at
                    ):
                        if (
                            not alive
                            and row.status == "scheduled"
                            and attempts < 3
                            and stamp - row.claimed_at < STARTUP
                        ):
                            # The relay may not have both tracks at the first pull.
                            # No media was served yet, so a fresh HLS sequence is safe.
                            shutil.rmtree(directory)
                            directory.mkdir(mode=0o700)
                            attempts += 1
                            child = spawn(
                                encoder(port, current, access, adaptive), directory
                            )
                            continue
                        published = ready(current)
                        fault = not alive or output_size(directory) > storage_limit
                        if stamp - row.claimed_at > MAX_DURATION:
                            finish(row, "offline")
                        elif fault:
                            finish(
                                row,
                                "offline"
                                if row.status == "live" and child.returncode == 0
                                else "failed",
                            )
                        elif published:
                            age = (
                                stamp.timestamp()
                                - (directory / ("v0.m3u8" if adaptive else "live.m3u8"))
                                .stat()
                                .st_mtime
                            )
                            if age >= INPUT_IDLE:
                                finish(row, "failed")
                            else:
                                row.status = "live"
                                row.heartbeat_at = stamp
                        elif stamp - row.claimed_at > STARTUP or (
                            row.heartbeat_at
                            and stamp - row.heartbeat_at > timedelta(seconds=INPUT_IDLE)
                        ):
                            finish(row, "failed")
                        if row.status in ("scheduled", "live"):
                            continue
                    keep_replay = bool(
                        row
                        and row.status == "offline"
                        and row.archive_requested
                        and row.heartbeat_at
                    )
                terminate(child)
                drop(current)
                if keep_replay and capture(current, adaptive):
                    with factory.begin() as db:
                        archived = db.get(Broadcast, current, with_for_update=True)
                        if archived is not None and archived.status == "offline":
                            archived.archive_until = now() + REPLAY_AGE
                        else:
                            archive_path(current).unlink(missing_ok=True)
                shutil.rmtree(directory)
                current = None
                child = None
            with factory.begin() as db:
                row = db.scalar(
                    select(Broadcast)
                    .where(Broadcast.status == "scheduled")
                    .with_for_update()
                )
                if row is None:
                    continue
                if row.claimed_at is None:
                    if row.publish_before <= now():
                        finish(row, "offline")
                    continue
                current = row.id
                folder = root / current.hex
                folder.mkdir(mode=0o700)
                attempts = 1
                child = spawn(encoder(port, current, access, adaptive), folder)
    finally:
        if child is not None:
            terminate(child)
        if current is not None:
            drop(current)
            shutil.rmtree(root / current.hex, ignore_errors=True)
            try:
                with factory.begin() as db:
                    row = db.get(Broadcast, current, with_for_update=True)
                    if row and row.status in ("scheduled", "live"):
                        finish(row, "failed")
            except SQLAlchemyError:
                logger.warning("Database unavailable during live cleanup")


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    root = live_root()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    port = int(os.getenv("STREAMX_RTMP_LISTEN_PORT", "1935"))
    if not 1024 <= port < 65536 or port in (CALLBACK, RELAY_CONTROL):
        raise ValueError("Invalid RTMP listen port")
    engine = engine_for(os.environ["STREAMX_DATABASE_URL"])
    factory = sessionmaker(engine)
    stopping = Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopping.set())
    access = token_urlsafe(32)
    try:
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lock:
            if not lock.scalar(text("SELECT pg_try_advisory_lock(19358190)")):
                raise RuntimeError("A live worker is already active")
            with factory.begin() as db:
                for row in db.scalars(
                    select(Broadcast)
                    .where(
                        Broadcast.status.in_(("live", "scheduled")),
                        Broadcast.claimed_at.is_not(None),
                    )
                    .with_for_update()
                ):
                    finish(row, "failed")
            for folder in root.iterdir():
                if (
                    re.fullmatch(r"[a-f0-9]{32}", folder.name)
                    and folder.is_dir()
                    and not folder.is_symlink()
                ):
                    shutil.rmtree(folder)
            reconcile(factory, root)
            with (
                TemporaryDirectory(prefix="streamx-live-") as path,
                HTTPServer(
                    ("127.0.0.1", CALLBACK), notifier(factory, access)
                ) as server,
            ):
                directory = Path(path)
                configuration = directory / "nginx.conf"
                configuration.write_text(nginx_config(port), encoding="ascii")
                listener = Thread(target=server.serve_forever, daemon=True)
                listener.start()
                relay = spawn(
                    ["nginx", "-p", path, "-c", str(configuration)], directory
                )
                try:
                    supervise(factory, root, port, access, relay, stopping)
                finally:
                    terminate(relay)
                    server.shutdown()
                    listener.join(timeout=5)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
