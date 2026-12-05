"""Keep challenge requests, results and unadjusted verdict inputs."""

import sqlalchemy as sa
from alembic import op

from services.profile.db import JsonDocument

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("runs", sa.Column("challenge_request", JsonDocument))
    op.add_column("runs", sa.Column("challenge_result", JsonDocument))
    op.add_column("verdicts", sa.Column("evaluation", JsonDocument))


def downgrade() -> None:
    if (
        op.get_bind()
        .execute(sa.text("SELECT 1 FROM runs WHERE workflow = 'challenge' LIMIT 1"))
        .first()
    ):
        raise RuntimeError("Export and remove challenge runs before downgrading to 0003")
    op.drop_column("verdicts", "evaluation")
    op.drop_column("runs", "challenge_result")
    op.drop_column("runs", "challenge_request")
