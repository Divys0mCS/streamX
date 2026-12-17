"""Package an already authorized MP4 source into the integrated HLS profile."""

import argparse
import hashlib
import os
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from ..db.models import Playable
from ..db.session import engine_for, transaction
from .hls import PROFILE, package
from .models import MediaSource
from .providers import DEMO_HLS_REF, DEMO_REF
from .resolver import find
from .storage import LocalStorage
from .validation import inspect_mp4


def register_hls(
    db: Session, parent_id: UUID, origin_folder: Path | None = None, priority: int = 5
) -> UUID:
    parents = find(db, source=parent_id)
    if not parents or not 0 <= priority <= 100:
        raise ValueError("Expected an eligible registered MP4")
    parent, key = parents[0]
    if (
        parent.kind == "local_mp4"
        and parent.provider == "local"
        and key
        and origin_folder is None
    ):
        storage = LocalStorage.configured()
        storage.size(key)
        specimen = storage.path(key)
        destination = specimen.with_suffix(".hls")
        kind, reference = "local_hls", None
    elif parent.kind == "remote_mp4" and origin_folder is not None:
        specimen = origin_folder.resolve() / "signal-demo.mp4"
        destination = specimen.parent / "signal-hls"
        kind, reference = "remote_hls", DEMO_HLS_REF
    else:
        raise ValueError("Remote packaging requires the synthetic origin directory")
    meta = inspect_mp4(specimen)
    with specimen.open("rb") as stream:
        checksum = hashlib.file_digest(stream, "sha256").hexdigest()
    if (
        kind == "local_hls"
        and parent.fingerprint
        != hashlib.sha256(f"local_mp4:None:{checksum}".encode()).hexdigest()
    ):
        raise ValueError("Specimen does not match the registered object")
    if (
        kind == "remote_hls"
        and parent.fingerprint
        != hashlib.sha256(f"remote_mp4:{DEMO_REF}:{checksum}".encode()).hexdigest()
    ):
        raise ValueError("Wrong synthetic origin specimen")

    package(specimen, destination, meta["duration_ms"] / 1000)
    db.scalar(
        select(Playable.id).where(Playable.id == parent.playable_id).with_for_update()
    )
    fingerprint = parent.id.hex + PROFILE
    existing = db.scalar(
        select(MediaSource).where(
            MediaSource.playable_id == parent.playable_id,
            MediaSource.fingerprint == fingerprint,
        )
    )
    if existing:
        if reference:
            existing.verified_duration_ms = meta["duration_ms"]
        return existing.id
    source = MediaSource(
        playable_id=parent.playable_id,
        asset_id=parent.asset_id,
        kind=kind,
        provider=parent.provider,
        external_ref=reference,
        fingerprint=fingerprint,
        priority=priority,
        verified_duration_ms=meta["duration_ms"] if reference else None,
        enabled=True,
        rights=parent.rights,
        rights_holder=parent.rights_holder,
        origin=parent.origin,
        license_type=parent.license_type,
        attribution=parent.attribution,
        territory=parent.territory,
        verified_at=parent.verified_at,
        rights_expires_at=parent.rights_expires_at,
    )
    db.add(source)
    db.flush()
    return source.id


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mp4_source", type=UUID)
    parser.add_argument("--origin-folder", type=Path)
    parser.add_argument("--priority", type=int, default=5)
    args = parser.parse_args()
    engine = engine_for(os.environ["STREAMX_DATABASE_URL"])
    try:
        with transaction(sessionmaker(engine)) as db:
            source = register_hls(
                db, args.mp4_source, args.origin_folder, args.priority
            )
        print("HLS source registered:", source)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
