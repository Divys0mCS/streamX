"""Playback capabilities and the fixed synthetic remote origin."""

import os
import re

DEMO_ORIGIN = "http://127.0.0.1:8175"
DEMO_REF = DEMO_ORIGIN + "/signal-demo.mp4"
DEMO_HLS_REF = DEMO_ORIGIN + "/signal-hls/index.m3u8"
CAPABILITIES = (
    "direct_playback",
    "seeking",
    "speed",
    "quality",
    "multiple_audio",
    "subtitles",
    "fullscreen",
    "events",
    "resume",
    "watch_party",
)


def remote_enabled() -> bool:
    return os.getenv("STREAMX_DEMO_REMOTE") == "1"


def checked_remote(
    provider: str, reference: str | None, kind: str = "remote_mp4"
) -> str:
    expected = DEMO_HLS_REF if kind == "remote_hls" else DEMO_REF
    if (
        not remote_enabled()
        or provider != "synthetic-loopback"
        or reference != expected
    ):
        raise ValueError("Remote media origin is not approved")
    return expected


def capabilities(kind: str) -> dict[str, bool]:
    native = kind in {"local_mp4", "remote_mp4", "local_hls", "remote_hls"}
    return {
        key: native
        and key in {"direct_playback", "seeking", "speed", "fullscreen", "events"}
        for key in CAPABILITIES
    }


def local_key(key: str | None) -> bool:
    return key is not None and bool(re.fullmatch(r"[0-9a-f]{64}\.mp4", key))


def official_destination(reference: str | None) -> str | None:
    """Validate navigation to one operator-approved HTTPS provider."""
    from urllib.parse import urlsplit

    configured = os.getenv("STREAMX_OFFICIAL_ORIGIN", "")
    if (
        not configured
        or reference is None
        or len(reference) > 1024
        or not reference.isascii()
    ):
        return None
    try:
        url = urlsplit(reference)
        host = url.hostname or ""
        if (
            url.scheme == "https"
            and configured == "https://" + host
            and url.netloc == host
            and re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,63}", host)
            and not host.endswith((".local", ".internal", ".localhost"))
            and re.fullmatch(r"/[A-Za-z0-9/_-]+", url.path)
            and not url.query
            and not url.fragment
            and reference == "https://" + host + url.path
        ):
            return reference
    except ValueError:
        pass
    return None
