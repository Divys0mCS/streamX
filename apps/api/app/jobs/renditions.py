"""Attempt-scoped private storage and crash reconciliation."""

import logging
import os
import shutil
from datetime import timedelta
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from ..auth.routes import now
from ..media.s3 import S3Storage
from ..media.storage import LocalStorage
from .hls_package import package
from .models import MediaJob, RenditionSet
from .staging import path_for
from .transcode import PROFILES, Progress, encode, fingerprint

# Must outlast the encoder, bounded storage calls and final registration.
CLEANUP_DELAY = timedelta(minutes=15)
NAMES = tuple(f"{height}p.mp4" for height in PROFILES) + ("thumbnail.jpg",)
logger = logging.getLogger("streamx.jobs")


def work_path(token: UUID) -> Path:
    return path_for(token).parent / f".rendition-{token.hex}"


def output_path(token: UUID) -> Path:
    root = LocalStorage.configured().root / ".renditions"
    if root.is_symlink():
        raise ValueError("Private rendition root cannot be a symbolic link")
    return root / token.hex


def sync_directory(path: Path) -> None:
    if hasattr(os, "O_DIRECTORY"):
        descriptor = os.open(path, os.O_DIRECTORY | os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


def build(
    source: Path,
    token: UUID,
    heights: list[int],
    backend: str,
    progress: Progress,
) -> dict[str, Any]:
    folder = work_path(token)
    folder.mkdir(mode=0o700)
    manifest = encode(source, folder, heights, progress)
    hls = package(folder, manifest["renditions"], lambda: progress(87))
    manifest["hls"] = hls
    records = [*manifest["renditions"], manifest["thumbnail"]]
    deadline = monotonic() + 180

    def storing() -> None:
        if monotonic() > deadline:
            raise OSError("Private rendition storage deadline exceeded")
        progress(90)

    if backend == "s3":
        store = S3Storage()
        for item in records:
            storing()
            name = str(item["name"])
            store.put(
                f"{token.hex}/{name}",
                folder / name,
                str(item["sha256"]),
                area="renditions",
            )
        for name in hls["objects"]:
            storing()
            item_path = folder / "hls" / name
            store.put(
                f"{token.hex}/{name}",
                item_path,
                fingerprint(item_path),
                area="adaptive",
            )
    else:
        destination = output_path(token)
        destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        destination.mkdir(mode=0o700)
        for item in records:
            storing()
            name = str(item["name"])
            stored = destination / name
            shutil.copyfile(folder / name, stored)
            with stored.open("rb") as stream:
                os.fsync(stream.fileno())
            if fingerprint(stored) != item["sha256"]:
                raise OSError("Private rendition checksum mismatch")
        (destination / "hls").mkdir(mode=0o700)
        for name in hls["objects"]:
            storing()
            original = folder / "hls" / name
            stored = destination / "hls" / name
            shutil.copyfile(original, stored)
            with stored.open("rb") as stream:
                os.fsync(stream.fileno())
            if fingerprint(stored) != fingerprint(original):
                raise OSError("Private HLS checksum mismatch")
        sync_directory(destination / "hls")
        for directory in (destination, destination.parent, destination.parent.parent):
            sync_directory(directory)
    # On an interruption the journal keeps ownership of both working and stored files.
    shutil.rmtree(folder)
    return manifest


def discard(factory: sessionmaker[Session], token: UUID) -> None:
    with factory.begin() as db:
        batch = db.get(RenditionSet, token, with_for_update=True)
        if batch is None or batch.status != "pending":
            return
        job = db.get(MediaJob, batch.job_id)
        if (
            job
            and job.lease_token == token
            and job.lease_until
            and job.lease_until > now()
        ):
            return
        try:
            folder = work_path(token)
            if folder.exists():
                shutil.rmtree(folder)
                sync_directory(folder.parent)
            if batch.backend == "s3":
                store = S3Storage()
                store.discard_adaptive(token.hex)
                for name in NAMES:
                    store.delete(f"{token.hex}/{name}", area="renditions")
            else:
                destination = output_path(token)
                if destination.exists():
                    shutil.rmtree(destination)
                    sync_directory(destination.parent)
        except (OSError, ValueError):
            batch.cleanup_at = now() + timedelta(minutes=1)
            logger.warning("Private rendition reconciliation deferred for %s", token)
        else:
            db.delete(batch)


def reconcile(factory: sessionmaker[Session]) -> None:
    with factory() as db:
        expired = list(
            db.scalars(
                select(RenditionSet.id)
                .where(
                    RenditionSet.status == "pending", RenditionSet.cleanup_at <= now()
                )
                .order_by(RenditionSet.cleanup_at)
                .limit(2)
            )
        )
    for token in expired:
        discard(factory, token)
