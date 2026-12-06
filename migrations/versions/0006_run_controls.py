"""One durable row per run for admissions and the pre-dispatch approval checkpoint."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "run_controls",
        sa.Column(
            "run_id", sa.String(128), sa.ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("limits", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("reserved", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=False),
        sa.Column("approval", sa.JSON().with_variant(JSONB(), "postgresql"), nullable=True),
        sa.Column("approval_status", sa.String(16), nullable=True),
        sa.Column("approval_expiry", sa.DateTime(timezone=True), nullable=True),
        sa.Column("root_step", sa.Integer(), nullable=True),
    )
    op.create_index(
        "ix_run_controls_approval", "run_controls", ["approval_status", "approval_expiry"]
    )


def downgrade() -> None:
    op.drop_index("ix_run_controls_approval", table_name="run_controls")
    op.drop_table("run_controls")
