"""Persist a Validate clarification before dispatch."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("clarification_question", sa.String(256)))
    op.add_column("runs", sa.Column("clarification_answer", sa.String(512)))


def downgrade() -> None:
    op.drop_column("runs", "clarification_answer")
    op.drop_column("runs", "clarification_question")
