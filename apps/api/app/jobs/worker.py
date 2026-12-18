"""Redis Streams transport. Run one or more independent worker processes."""

import logging
import os
import signal
from datetime import timedelta
from threading import Event
from typing import Any
from uuid import UUID, uuid4

from redis import Redis
from redis.exceptions import RedisError, ResponseError
from sqlalchemy import or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from ..auth.routes import now
from ..db.session import engine_for
from .models import MediaJob
from .renditions import reconcile
from .service import LEASE, process, recover

STREAM = "streamx:media:jobs"
DEAD = "streamx:media:dead"
GROUP = "media-v1"
logger = logging.getLogger("streamx.jobs")


class Worker:
    def __init__(self, factory: sessionmaker[Session], redis: Redis) -> None:
        self.factory = factory
        self.redis = redis
        self.consumer = uuid4().hex
        self.cursor = "0-0"

    def group(self) -> None:
        try:
            self.redis.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    def dispatch(self) -> None:
        with self.factory.begin() as db:
            recover(db)
            stamp = now()
            pending = db.scalars(
                select(MediaJob)
                .where(
                    or_(
                        (MediaJob.status == "queued")
                        & (MediaJob.available_at <= stamp)
                        & or_(
                            MediaJob.notified_at.is_(None),
                            MediaJob.notified_at <= stamp - timedelta(seconds=30),
                        ),
                        (MediaJob.status == "dead") & MediaJob.notified_at.is_(None),
                    )
                )
                .order_by(MediaJob.available_at, MediaJob.id)
                .limit(32)
                .with_for_update(skip_locked=True)
            )
            for job in pending:
                if job.status == "dead":
                    self.redis.xadd(
                        DEAD, {"job": str(job.id)}, maxlen=256, approximate=False
                    )
                else:
                    self.redis.xadd(STREAM, {"job": str(job.id)})
                # A crash between XADD and commit may duplicate delivery, not lose the job.
                job.notified_at = stamp

    def handle(self, message_id: str, fields: dict[str, str]) -> None:
        try:
            identifier = UUID(fields.get("job", ""))
        except ValueError:
            identifier = None
        if identifier is not None:
            process(self.factory, identifier)
        with self.redis.pipeline(transaction=True) as pipe:
            pipe.xack(STREAM, GROUP, message_id)
            pipe.xdel(STREAM, message_id)
            pipe.execute()

    def once(self, stopping: Event | None = None) -> None:
        reconcile(self.factory)
        self.dispatch()
        if stopping and stopping.is_set():
            return
        abandoned: Any = self.redis.xautoclaim(
            STREAM,
            GROUP,
            self.consumer,
            int(LEASE.total_seconds() * 1000),
            self.cursor,
            count=1,
        )
        self.cursor = abandoned[0]
        if abandoned[1]:
            message_id, fields = abandoned[1][0]
            if not stopping or not stopping.is_set():
                self.handle(message_id, fields)
            return
        batches: Any = self.redis.xreadgroup(
            GROUP, self.consumer, {STREAM: ">"}, count=1, block=1000
        )
        for _, messages in batches:
            for message_id, fields in messages:
                if not stopping or not stopping.is_set():
                    self.handle(message_id, fields)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    redis = Redis.from_url(
        os.environ["STREAMX_REDIS_URL"],
        decode_responses=True,
        socket_connect_timeout=3,
        socket_timeout=4,
    )
    engine = engine_for(os.environ["STREAMX_DATABASE_URL"])
    worker = Worker(sessionmaker(engine), redis)
    stopping = Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopping.set())
    needs_group = True
    try:
        while not stopping.is_set():
            try:
                if needs_group:
                    worker.group()
                    needs_group = False
                worker.once(stopping)
            except (RedisError, SQLAlchemyError):
                needs_group = True
                logger.warning("Queue or database unavailable; retrying")
                stopping.wait(3)
    finally:
        redis.close()
        engine.dispose()


if __name__ == "__main__":
    main()
