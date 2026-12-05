"""Persist Discover and allow multiple verdicts per run."""

import sqlalchemy as sa
from alembic import op

from services.profile.db import JsonDocument

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.alter_column("idea_id", existing_type=sa.String(128), nullable=True)
        batch.alter_column("idea_version", existing_type=sa.Integer(), nullable=True)
        batch.add_column(sa.Column("discover_request", JsonDocument))
        batch.add_column(sa.Column("discover_result", JsonDocument))
    _verdict_key(["run_id", "idea_id"])


def downgrade() -> None:
    if (
        op.get_bind()
        .execute(sa.text("SELECT 1 FROM runs WHERE workflow = 'discover' LIMIT 1"))
        .first()
    ):
        raise RuntimeError("Export and remove Discover runs before downgrading to 0002")
    _verdict_key(["run_id"])
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("discover_result")
        batch.drop_column("discover_request")
        batch.alter_column("idea_id", existing_type=sa.String(128), nullable=False)
        batch.alter_column("idea_version", existing_type=sa.Integer(), nullable=False)


def _verdict_key(columns: list[str]) -> None:
    name = "verdicts_pkey"
    with op.batch_alter_table("verdicts", naming_convention={"pk": "%(table_name)s_pkey"}) as batch:
        batch.drop_constraint(name, type_="primary")
        batch.create_primary_key(name, columns)
