"""Bounded cleanup shared by room API instances."""

import asyncio
import json
import logging

from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from ..auth.routes import now
from .models import Room

logger = logging.getLogger("uvicorn.error")


def purge_rooms(factory: sessionmaker[Session]) -> int:
    with factory.begin() as db:
        expired = (
            select(Room.id)
            .where(Room.expires_at <= now())
            .order_by(Room.expires_at, Room.id)
            .limit(100)
            .with_for_update(skip_locked=True)
        )
        return len(
            db.scalars(
                delete(Room).where(Room.id.in_(expired)).returning(Room.id)
            ).all()
        )


async def maintain_rooms(factory: sessionmaker[Session]) -> None:
    while True:
        await asyncio.sleep(60)
        try:
            count = await run_in_threadpool(purge_rooms, factory)
            if count:
                logger.info(json.dumps({"event": "rooms_purged", "count": count}))
        except SQLAlchemyError:
            logger.warning('{"event":"room_cleanup_unavailable"}')
