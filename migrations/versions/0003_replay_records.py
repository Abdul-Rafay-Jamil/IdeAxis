"""Store protected Validate replay bundles.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "replay_records",
        sa.Column(
            "run_id", sa.String(128), sa.ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.Text(), nullable=True),
    )
    op.create_index("ix_replay_records_expires_at", "replay_records", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_replay_records_expires_at", table_name="replay_records")
    op.drop_table("replay_records")
