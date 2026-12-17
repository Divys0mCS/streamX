"""private viewing library

Revision ID: 0005_viewing_library
Revises: 0004_media_sources
Create Date: 2026-12-17 16:46:16.317268

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "0005_viewing_library"
down_revision: Union[str, Sequence[str], None] = "0004_media_sources"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "watchlist_items",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("title_id", sa.Uuid(), nullable=False),
        sa.Column(
            "added_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["title_id"],
            ["titles.id"],
            name=op.f("fk_watchlist_items_title_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_watchlist_items_user_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "title_id", name=op.f("pk_watchlist_items")),
    )
    op.create_index(
        "ix_watchlist_recent",
        "watchlist_items",
        ["user_id", "added_at", "title_id"],
        unique=False,
    )
    op.create_table(
        "viewing_progress",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("playable_id", sa.Uuid(), nullable=False),
        sa.Column("revision", sa.Uuid(), nullable=False),
        sa.Column("position_ms", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("completed", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(position_ms IS NULL AND duration_ms IS NULL AND updated_at IS NULL AND NOT completed) OR (position_ms IS NOT NULL AND duration_ms IS NOT NULL AND updated_at IS NOT NULL AND duration_ms > 0 AND position_ms BETWEEN 0 AND duration_ms)",
            name=op.f("ck_viewing_progress_valid_progress"),
        ),
        sa.ForeignKeyConstraint(
            ["playable_id"],
            ["playables.id"],
            name=op.f("fk_viewing_progress_playable_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_viewing_progress_user_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "user_id", "playable_id", name=op.f("pk_viewing_progress")
        ),
    )
    op.create_index(
        "ix_viewing_progress_recent",
        "viewing_progress",
        ["user_id", "updated_at", "playable_id"],
        unique=False,
    )
    op.add_column(
        "media_sources", sa.Column("verified_duration_ms", sa.Integer(), nullable=True)
    )
    op.create_check_constraint(
        op.f("ck_media_sources_verified_duration"),
        "media_sources",
        "verified_duration_ms IS NULL OR verified_duration_ms > 0",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        op.f("ck_media_sources_verified_duration"), "media_sources", type_="check"
    )
    op.drop_column("media_sources", "verified_duration_ms")
    op.drop_index("ix_viewing_progress_recent", table_name="viewing_progress")
    op.drop_table("viewing_progress")
    op.drop_index("ix_watchlist_recent", table_name="watchlist_items")
    op.drop_table("watchlist_items")
