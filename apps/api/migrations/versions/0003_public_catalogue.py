"""Add catalogue publication and optional episode metadata."""

from uuid import NAMESPACE_URL, uuid5

import sqlalchemy as sa
from alembic import op

revision = "0003_public_catalogue"
down_revision = "0002_identity"
branch_labels = None
depends_on = None

# Frozen mapping from the 14 original P1.2 fixture IDs.
DEMO_IDS = tuple(
    uuid5(NAMESPACE_URL, f"urn:streamx:catalogue:v1:fixture-{n}") for n in range(1, 15)
)


def upgrade() -> None:
    op.add_column(
        "titles",
        sa.Column("published", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    titles = sa.table(
        "titles", sa.column("id", sa.Uuid()), sa.column("published", sa.Boolean())
    )
    op.execute(titles.update().where(titles.c.id.in_(DEMO_IDS)).values(published=True))
    op.add_column("episodes", sa.Column("synopsis", sa.String()))
    op.add_column("episodes", sa.Column("duration_ms", sa.Integer()))
    op.create_check_constraint(
        op.f("ck_episodes_duration"),
        "episodes",
        "duration_ms IS NULL OR duration_ms > 0",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_episodes_duration"), "episodes", type_="check")
    op.drop_column("episodes", "duration_ms")
    op.drop_column("episodes", "synopsis")
    op.drop_column("titles", "published")
