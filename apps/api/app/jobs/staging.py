"""Private staging shared by the upload API and authorized workers."""

import hashlib
import os
from pathlib import Path
from uuid import UUID

from ..media.storage import LocalStorage


def path_for(job: UUID) -> Path:
    configured = os.getenv("STREAMX_JOB_ROOT")
    if not configured:
        raise ValueError("Job staging is not configured")
    root = LocalStorage(Path(configured)).root
    media = os.getenv("STREAMX_MEDIA_ROOT")
    if media and (
        root.is_relative_to(Path(media).resolve())
        or Path(media).resolve().is_relative_to(root)
    ):
        raise ValueError("Use separate directories for staging and delivery")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root / f"{job.hex}.mp4"


def verify(path: Path, size: int, checksum: str) -> None:
    if path.is_symlink() or path.stat().st_size != size:
        raise ValueError("Staged specimen is missing or changed")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != checksum:
            raise ValueError("Staged specimen checksum changed")
