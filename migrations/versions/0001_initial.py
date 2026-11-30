"""Users, profiles, ideas, runs, events, traces and verdicts.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

JSON_DOC = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
TIMESTAMP = sa.DateTime(timezone=True)


def _user_fk() -> sa.ForeignKey:
    return sa.ForeignKey("users.id", ondelete="CASCADE")


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
    )
    op.create_table(
        "profiles",
        sa.Column("user_id", sa.String(128), _user_fk(), primary_key=True),
        sa.Column("skills", JSON_DOC, nullable=False),
        sa.Column("hours_per_week", sa.Float, nullable=False),
        sa.Column("weeks_available", sa.Integer, nullable=False),
        sa.Column("team_size", sa.Integer, nullable=False),
        sa.Column("compute", sa.String(32), nullable=False),
        sa.Column("goal", sa.String(32), nullable=False),
        sa.Column("interests", JSON_DOC, nullable=False),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("updated_at", TIMESTAMP, nullable=False),
    )
    op.create_table(
        "ideas",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("user_id", sa.String(128), _user_fk(), nullable=False),
        sa.Column("title", sa.String(4096), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("latest_version", sa.Integer, nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
    )
    op.create_index("ix_ideas_user_created", "ideas", ["user_id", "created_at"])
    op.create_table(
        "idea_versions",
        sa.Column(
            "idea_id",
            sa.String(128),
            sa.ForeignKey("ideas.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("version", sa.Integer, primary_key=True),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
    )
    op.create_table(
        "runs",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("user_id", sa.String(128), _user_fk(), nullable=False),
        sa.Column("idea_id", sa.String(128), nullable=False),
        sa.Column("idea_version", sa.Integer, nullable=False),
        sa.Column("workflow", sa.String(32), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("profile_version", sa.Integer, nullable=False),
        sa.Column("profile_snapshot", JSON_DOC, nullable=False),
        sa.Column("evidence_mode", sa.String(16), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=True),
        sa.Column("cost_usd", sa.Float, nullable=False),
        sa.Column("error", sa.Text, nullable=True),
        sa.Column("event_seq", sa.Integer, nullable=False),
        sa.Column("trace_seq", sa.Integer, nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
        sa.Column("updated_at", TIMESTAMP, nullable=False),
        sa.ForeignKeyConstraint(
            ["idea_id", "idea_version"],
            ["idea_versions.idea_id", "idea_versions.version"],
            name="fk_runs_idea_version",
        ),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_runs_user_idempotency"),
    )
    op.create_index("ix_runs_user_created", "runs", ["user_id", "created_at"])
    op.create_index("ix_runs_idea", "runs", ["idea_id", "idea_version"])
    for table, key in (("run_events", "sequence"), ("trace_records", "step_id")):
        op.create_table(
            table,
            sa.Column(
                "run_id",
                sa.String(128),
                sa.ForeignKey("runs.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column(key, sa.Integer, primary_key=True),
            sa.Column("payload", JSON_DOC, nullable=False),
        )
    op.create_table(
        "verdicts",
        sa.Column(
            "run_id",
            sa.String(128),
            sa.ForeignKey("runs.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("idea_id", sa.String(128), nullable=False),
        sa.Column("idea_version", sa.Integer, nullable=False),
        sa.Column("decision", sa.String(32), nullable=False),
        sa.Column("payload", JSON_DOC, nullable=False),
        sa.Column("created_at", TIMESTAMP, nullable=False),
    )
    op.create_index("ix_verdicts_idea", "verdicts", ["idea_id", "idea_version"])


def downgrade() -> None:
    for table in (
        "verdicts",
        "trace_records",
        "run_events",
        "runs",
        "idea_versions",
        "ideas",
        "profiles",
        "users",
    ):
        op.drop_table(table)
