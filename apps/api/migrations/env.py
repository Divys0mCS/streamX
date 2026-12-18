import os

from alembic import context

from app.auth.models import LoginSession, Role, User  # noqa: F401
from app.ingest.models import AdminChange, ImportedMetadata  # noqa: F401
from app.jobs.models import MediaJob, RenditionSet  # noqa: F401
from app.library import ViewingProgress, WatchlistItem  # noqa: F401
from app.live.models import Broadcast, Channel, Program  # noqa: F401
from app.media.models import MediaSource, PlaybackSession  # noqa: F401
from app.rooms.models import Membership, Room  # noqa: F401
from app.db.models import Base
from app.db.session import database_url, engine_for

raw = os.environ["STREAMX_DATABASE_URL"]
if context.is_offline_mode():
    context.configure(
        url=database_url(raw), target_metadata=Base.metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = engine_for(raw)
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, target_metadata=Base.metadata)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()
