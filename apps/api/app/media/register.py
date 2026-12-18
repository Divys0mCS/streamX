"""Trusted operator command. Rights input is an explicit attestation."""

import argparse
import hashlib
import os
from datetime import datetime, timezone
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from ..db.models import (
    AudioTrack,
    Episode,
    Language,
    MediaAsset,
    Playable,
    Season,
    SubtitleTrack,
    Title,
)
from ..db.session import engine_for, transaction
from .models import MediaSource
from .providers import DEMO_REF, checked_remote, official_destination
from .s3 import S3Storage
from .storage import MAX_SIZE, LocalStorage
from .validation import inspect_mp4


def playable_for(
    db: Session, slug: str, season: int | None = None, episode: int | None = None
) -> UUID:
    if (season is None) != (episode is None):
        raise ValueError("Select both season and episode")
    if season is None:
        query = (
            select(Playable.id)
            .join(Title, Playable.movie_id == Title.id)
            .where(Title.slug == slug)
        )
    else:
        query = (
            select(Playable.id)
            .join(Episode, Episode.id == Playable.episode_id)
            .join(Season, Season.id == Episode.season_id)
            .join(Title, Title.id == Season.title_id)
            .where(
                Title.slug == slug, Season.number == season, Episode.number == episode
            )
        )
    result = db.scalar(query)
    if result is None:
        raise ValueError("No matching playable")
    return result


def provenance(
    holder: str, license_type: str, attribution: str, origin: str
) -> dict[str, str]:
    data = {
        "rights_holder": holder.strip(),
        "license_type": license_type.strip(),
        "attribution": attribution.strip(),
        "origin": origin.strip(),
    }
    if (
        not data["rights_holder"]
        or not data["license_type"]
        or not data["origin"]
        or any(
            len(data[k]) > limit
            for k, limit in (
                ("rights_holder", 180),
                ("license_type", 80),
                ("attribution", 1000),
                ("origin", 180),
            )
        )
    ):
        raise ValueError("Provide bounded rights provenance")
    return data


def verify_demo_origin(specimen: Path, size: int) -> None:
    """Fixed loopback origin. No redirects and at most 64 network bytes read."""
    connection = HTTPConnection("127.0.0.1", 8175, timeout=3)
    try:
        connection.request("GET", "/signal-demo.mp4", headers={"Range": "bytes=0-63"})
        result = connection.getresponse()
        with specimen.open("rb") as file:
            expected = file.read(64)
        if (
            result.status != 206
            or result.getheader("Content-Type") != "video/mp4"
            or result.getheader("Content-Range") != f"bytes 0-63/{size}"
            or result.getheader("Content-Length") != "64"
            or result.read(64) != expected
        ):
            raise ValueError("Demo origin did not match the supplied specimen")
    except (OSError, HTTPException) as exc:
        raise ValueError("Demo origin is unavailable or invalid") from exc
    finally:
        connection.close()


def register_source(
    db: Session,
    playable_id: UUID,
    kind: str,
    input_path: Path,
    rights: dict[str, str],
    *,
    priority: int = 10,
    reference: str | None = None,
    expires: datetime | None = None,
    territory: str | None = None,
    object_storage: S3Storage | None = None,
    written_objects: list[str] | None = None,
    registration_scope: UUID | None = None,
) -> UUID:
    if kind not in {"local_mp4", "remote_mp4"} or not 0 <= priority <= 100:
        raise ValueError("Unsupported registration profile")
    remote = kind == "remote_mp4"
    if remote:
        checked_remote("synthetic-loopback", reference)
    elif reference is not None:
        raise ValueError("Local media has no external reference")
    if not input_path.is_file() or not 0 < input_path.stat().st_size <= MAX_SIZE:
        raise ValueError("Expected a bounded local MP4 specimen")
    if object_storage and (remote or written_objects is None):
        raise ValueError("Object registration requires local MP4 and cleanup tracking")
    storage = None if remote or object_storage else LocalStorage.configured()
    if storage:
        storage.root.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Validate an immutable snapshot. The remote specimen already belongs to
    # its own origin directory and is never copied into local object storage.
    with NamedTemporaryFile(
        suffix=".mp4", dir=storage.root if storage else None, delete=False
    ) as temporary:
        snapshot = Path(temporary.name)
        try:
            with input_path.open("rb") as stream:
                remaining = MAX_SIZE + 1
                while remaining:
                    part = stream.read(min(64 * 1024, remaining))
                    if not part:
                        break
                    temporary.write(part)
                    remaining -= len(part)
            temporary.close()
            metadata = inspect_mp4(snapshot)
            if remote:
                verify_demo_origin(snapshot, metadata["size"])
            with snapshot.open("rb") as stream:
                checksum = hashlib.file_digest(stream, "sha256").hexdigest()
            source_key = (
                f"{kind}:{reference if not object_storage else 's3-private'}:{checksum}"
            )
            if registration_scope is not None:
                source_key += f":{registration_scope}"
            fingerprint = hashlib.sha256(source_key.encode()).hexdigest()
            if (
                db.scalar(
                    select(Playable.id)
                    .where(Playable.id == playable_id)
                    .with_for_update()
                )
                is None
            ):
                raise ValueError("Unknown playable")
            existing = db.scalar(
                select(MediaSource).where(
                    MediaSource.playable_id == playable_id,
                    MediaSource.fingerprint == fingerprint,
                )
            )
            if existing:
                if remote:
                    existing.verified_duration_ms = metadata["duration_ms"]
                if storage and existing.asset_id:
                    asset = db.get(MediaAsset, existing.asset_id)
                    if asset and asset.storage_key:
                        try:
                            storage.size(asset.storage_key)
                        except FileNotFoundError:
                            os.replace(snapshot, storage.path(asset.storage_key))
                return existing.id
            asset_id = None
            if storage or object_storage:
                if object_storage and written_objects is not None:
                    key = hashlib.sha256(uuid4().bytes).hexdigest() + ".mp4"
                    written_objects.append(key)
                    object_storage.put(key, snapshot, checksum)
                elif storage:
                    key = checksum + ".mp4"
                    if written_objects is not None:
                        key = hashlib.sha256(uuid4().bytes).hexdigest() + ".mp4"
                        written_objects.append(key)
                    os.replace(snapshot, storage.path(key))
                else:
                    raise ValueError("Storage backend missing")
                version = (
                    db.scalar(
                        select(func.max(MediaAsset.version)).where(
                            MediaAsset.playable_id == playable_id
                        )
                    )
                    or 0
                ) + 1
                asset = MediaAsset(
                    playable_id=playable_id,
                    version=version,
                    status="ready",
                    storage_key=key,
                    duration_ms=metadata["duration_ms"],
                )
                db.add(asset)
                db.flush()
                asset_id = asset.id
                languages = {
                    "eng": "english",
                    "hin": "hindi",
                    "tam": "tamil",
                    "kor": "korean",
                }
                for track in metadata["tracks"]:
                    language = languages.get(track.get("tags", {}).get("language"))
                    if not language or db.get(Language, language) is None:
                        continue
                    if track["codec_type"] == "audio":
                        db.add(
                            AudioTrack(
                                asset_id=asset.id,
                                language=language,
                                track_number=track["index"],
                                role="original",
                            )
                        )
                    elif track["codec_type"] == "subtitle":
                        db.add(
                            SubtitleTrack(
                                asset_id=asset.id,
                                language=language,
                                track_number=track["index"],
                                format=track["codec_name"][:16],
                            )
                        )
            source = MediaSource(
                playable_id=playable_id,
                asset_id=asset_id,
                kind=kind,
                provider="synthetic-loopback"
                if remote
                else ("s3-private" if object_storage else "local"),
                external_ref=reference,
                fingerprint=fingerprint,
                priority=priority,
                verified_duration_ms=metadata["duration_ms"] if remote else None,
                enabled=True,
                rights="authorized",
                verified_at=datetime.now(timezone.utc),
                rights_expires_at=expires,
                territory=territory,
                **rights,
            )
            db.add(source)
            db.flush()
            return source.id
        finally:
            snapshot.unlink(missing_ok=True)


def register_official(
    db: Session, playable: UUID, reference: str, rights: dict[str, str], priority: int
) -> UUID:
    value = official_destination(reference)
    if not value or not 0 <= priority <= 100:
        raise ValueError("Expected an approved HTTPS viewing destination")
    if (
        db.scalar(
            select(Playable.id)
            .where(Playable.id == playable, Playable.movie_id.is_not(None))
            .with_for_update()
        )
        is None
    ):
        raise ValueError("Official destination requires a movie playable")
    fingerprint = hashlib.sha256(("official_link:" + value).encode()).hexdigest()
    existing = db.scalar(
        select(MediaSource.id).where(
            MediaSource.playable_id == playable, MediaSource.fingerprint == fingerprint
        )
    )
    if existing:
        return existing
    row = MediaSource(
        playable_id=playable,
        kind="official_link",
        provider="official-https",
        external_ref=value,
        fingerprint=fingerprint,
        priority=priority,
        enabled=True,
        rights="authorized",
        verified_at=datetime.now(timezone.utc),
        **rights,
    )
    db.add(row)
    db.flush()
    return row.id


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("local_mp4", "remote_mp4", "official_link"))
    parser.add_argument("slug")
    parser.add_argument("file", type=Path, nargs="?")
    parser.add_argument("--reference")
    parser.add_argument("--season", type=int)
    parser.add_argument("--episode", type=int)
    parser.add_argument("--priority", type=int, default=10)
    parser.add_argument("--expires", type=datetime.fromisoformat)
    parser.add_argument(
        "--territory",
        help="Record a territorial restriction. Playback fails closed for restricted sources.",
    )
    parser.add_argument("--rights-holder", required=True)
    parser.add_argument("--license", required=True)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--attribution", default="")
    parser.add_argument("--confirm-rights", action="store_true", required=True)
    args = parser.parse_args()
    if args.expires and (
        args.expires.tzinfo is None or args.expires <= datetime.now(timezone.utc)
    ):
        parser.error("Specify a future expiration with an explicit UTC offset")
    if args.territory is not None and not 1 <= len(args.territory.strip()) <= 80:
        parser.error("Territory must contain 1–80 characters")
    data = provenance(args.rights_holder, args.license, args.attribution, args.origin)
    engine = engine_for(os.environ["STREAMX_DATABASE_URL"])
    try:
        with transaction(sessionmaker(engine)) as session:
            owner = playable_for(session, args.slug, args.season, args.episode)

            if args.kind == "official_link":
                if args.expires or args.territory:
                    parser.error("Restricted official destinations are deferred")
                if not args.reference or args.file:
                    parser.error("Official links require --reference")
                source = register_official(
                    session, owner, args.reference, data, args.priority
                )
            else:
                if not args.file or args.reference:
                    parser.error("MP4 registration requires a specimen file")
                source = register_source(
                    session,
                    owner,
                    args.kind,
                    args.file,
                    data,
                    priority=args.priority,
                    reference=DEMO_REF if args.kind == "remote_mp4" else None,
                    expires=args.expires,
                    territory=args.territory,
                )

        print("Media source registered:", source)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
