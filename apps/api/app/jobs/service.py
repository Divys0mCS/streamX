"""Atomic claim, source publication and retry state for one media job."""

import logging
from datetime import datetime, timedelta
from time import monotonic
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from ..auth.models import User
from ..auth.routes import now
from ..ingest.models import AdminChange
from ..media.register import register_source
from ..media.s3 import S3Storage
from ..media.storage import LocalStorage
from . import renditions
from .models import MediaJob, RenditionSet
from .staging import path_for, verify

LEASE = timedelta(seconds=120)
MAX_ATTEMPTS = 3
logger = logging.getLogger("streamx.jobs")


class LostLease(Exception):
    """The worker no longer owns final publication."""


def finish(job: MediaJob, status: str, error: str | None = None) -> None:
    job.status = status
    job.error = error
    job.lease_token = None
    job.lease_until = None
    job.notified_at = None


def failed(job: MediaJob, error: str, *, permanent: bool = False) -> None:
    if permanent or job.attempts >= MAX_ATTEMPTS:
        finish(job, "dead", error)
    else:
        finish(job, "queued", error)
        job.available_at = now() + timedelta(seconds=2**job.attempts)


def recover(db: Session) -> None:
    for job in db.scalars(
        select(MediaJob)
        .where(MediaJob.status == "running", MediaJob.lease_until <= now())
        .order_by(MediaJob.lease_until)
        .limit(32)
        .with_for_update(skip_locked=True)
    ):
        failed(job, "Worker lease expired.")


def cleanup(job_id: UUID) -> None:
    try:
        path_for(job_id).unlink(missing_ok=True)
    except (OSError, ValueError):
        logger.warning("Staged specimen cleanup failed for job %s", job_id)


def claim(factory: sessionmaker[Session], job_id: UUID) -> UUID | None:
    with factory.begin() as db:
        job = db.get(MediaJob, job_id, with_for_update=True)
        if not job or job.status != "queued" or job.available_at > now():
            return None
        token = uuid4()
        job.status = "running"
        job.attempts += 1
        job.progress = 10
        job.lease_token = token
        job.lease_until = now() + LEASE
        return token


def owns(job: MediaJob | None, token: UUID) -> bool:
    return bool(
        job
        and job.status == "running"
        and job.lease_token == token
        and job.lease_until
        and job.lease_until > now()
    )


def authorized(user: User | None) -> bool:
    return user is not None and user.status == "active" and user.role == "admin"


def process(factory: sessionmaker[Session], job_id: UUID) -> None:
    token = claim(factory, job_id)
    if token is None:
        return
    written: list[str] = []
    object_store = None
    committed = False
    manifest: dict[str, Any] | None = None
    batch_started = False
    try:
        with factory.begin() as db:
            job = db.get(MediaJob, job_id)
            if job is None or not owns(job, token):
                return
            if not authorized(db.get(User, job.actor_id) if job.actor_id else None):
                finish(job, "dead", "Submitting administrator is no longer active.")
                return
            playable, rights, backend, actor = (
                job.playable_id,
                dict(job.rights),
                job.backend,
                job.actor_id,
            )
            size, checksum = job.size, job.sha256
            heights = job.rendition_heights
        path = path_for(job_id)
        verify(path, size, checksum)
        if heights:
            with factory.begin() as db:
                job = db.get(MediaJob, job_id, with_for_update=True)
                if job is None or not owns(job, token):
                    return
                db.add(
                    RenditionSet(
                        id=token,
                        job_id=job_id,
                        backend=backend,
                        status="pending",
                        cleanup_at=now() + renditions.CLEANUP_DELAY,
                    )
                )
                batch_started = True

            last_check = 0.0
            previous = -1

            def progress(value: int) -> None:
                nonlocal last_check, previous
                tick = monotonic()
                if value == previous and tick - last_check < 1:
                    return
                with factory.begin() as db:
                    job = db.get(MediaJob, job_id, with_for_update=True)
                    if job is None or not owns(job, token):
                        raise LostLease()
                    job.progress = value
                    job.lease_until = now() + LEASE
                last_check, previous = tick, value

            manifest = renditions.build(path, token, heights, backend, progress)
            progress(95)
        else:
            with factory.begin() as db:
                job = db.get(MediaJob, job_id, with_for_update=True)
                if job is None or not owns(job, token):
                    return
                job.progress = 35
        replay_expiry = rights.pop("replay_expires_at", None)
        expires = datetime.fromisoformat(replay_expiry) if replay_expiry else None
        if expires is not None and expires <= now():
            raise ValueError("Replay rights have expired")
        object_store = S3Storage() if backend == "s3" else None
        with factory.begin() as db:
            source = register_source(
                db,
                playable,
                "local_mp4",
                path,
                rights,
                object_storage=object_store,
                written_objects=written,
                expires=expires,
                registration_scope=job_id if expires else None,
            )
            user = db.get(User, actor, with_for_update=True) if actor else None
            job = db.get(MediaJob, job_id, with_for_update=True)
            if job is None or not owns(job, token):
                raise LostLease()
            if not authorized(user):
                raise ValueError("Submitting administrator is no longer active.")
            if manifest is not None:
                batch = db.get(RenditionSet, token, with_for_update=True)
                if batch is None:
                    raise LostLease()
                batch.status = "ready"
                batch.manifest = manifest
            finish(job, "succeeded")
            job.source_id = source
            job.progress = 100
            db.add(
                AdminChange(
                    actor_id=actor, operation="register_source", target_id=source
                )
            )
        committed = True
        cleanup(job_id)
    except Exception as exc:
        with factory.begin() as db:
            job = db.get(MediaJob, job_id, with_for_update=True)
            # A lost connection after COMMIT can mean the outcome already persisted.
            batch = db.get(RenditionSet, token) if batch_started else None
            if (
                committed
                or (batch is not None and batch.status == "ready")
                or (not batch_started and job is not None and job.status == "succeeded")
            ):
                return
            if not isinstance(exc, LostLease) and job is not None and owns(job, token):
                if isinstance(exc, (ValueError, FileNotFoundError)):
                    failed(
                        job,
                        "Specimen or rendition failed media validation.",
                        permanent=True,
                    )
                else:
                    logger.warning(
                        "Retryable media processing failure for job %s", job_id
                    )
                    failed(job, "Processing service unavailable or timed out.")
        for key in written:
            try:
                if object_store:
                    object_store.delete(key)
                else:
                    LocalStorage.configured().path(key).unlink(missing_ok=True)
            except (OSError, ValueError):
                logger.warning("Media cleanup failed for job %s", job_id)
        if batch_started:
            renditions.discard(factory, token)
