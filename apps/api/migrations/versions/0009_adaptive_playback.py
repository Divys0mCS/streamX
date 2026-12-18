"""Bind a playback session to its published HLS package."""

import sqlalchemy as sa
from alembic import op

revision = "0009_adaptive_playback"
down_revision = "0008_private_renditions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "playback_sessions", sa.Column("rendition_set_id", sa.Uuid(), nullable=True)
    )
    op.create_foreign_key(
        op.f("fk_playback_sessions_rendition_set_id_rendition_sets"),
        "playback_sessions",
        "rendition_sets",
        ["rendition_set_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_playback_sessions_rendition_set_id_rendition_sets"),
        "playback_sessions",
        type_="foreignkey",
    )
    op.drop_column("playback_sessions", "rendition_set_id")
