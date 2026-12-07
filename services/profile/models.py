"""SQLAlchemy storage for M2. Keep the Alembic head in sync."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from services.profile.db import Base, JsonDocument, UtcDateTime


class UserRow(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    onboarding_draft: Mapped[dict[str, Any] | None] = mapped_column(JsonDocument, nullable=True)


class RevokedTokenRow(Base):
    __tablename__ = "revoked_tokens"

    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, index=True)


class ProfileRow(Base):
    __tablename__ = "profiles"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    skills: Mapped[list[str]] = mapped_column(JsonDocument, nullable=False)
    hours_per_week: Mapped[float] = mapped_column(Float, nullable=False)
    weeks_available: Mapped[int] = mapped_column(Integer, nullable=False)
    team_size: Mapped[int] = mapped_column(Integer, nullable=False)
    compute: Mapped[str] = mapped_column(String(32), nullable=False)
    goal: Mapped[str] = mapped_column(String(32), nullable=False)
    interests: Mapped[list[str]] = mapped_column(JsonDocument, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class IdeaRow(Base):
    __tablename__ = "ideas"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(4096), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    latest_version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)

    __table_args__ = (Index("ix_ideas_user_created", "user_id", "created_at"),)


class IdeaVersionRow(Base):
    __tablename__ = "idea_versions"

    idea_id: Mapped[str] = mapped_column(
        ForeignKey("ideas.id", ondelete="CASCADE"), primary_key=True
    )
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)


class RunRow(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    idea_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    idea_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    clarification_question: Mapped[str | None] = mapped_column(String(256))
    clarification_answer: Mapped[str | None] = mapped_column(String(512))
    discover_request: Mapped[dict[str, Any] | None] = mapped_column(JsonDocument, nullable=True)
    discover_result: Mapped[dict[str, Any] | None] = mapped_column(JsonDocument, nullable=True)
    challenge_request: Mapped[dict[str, Any] | None] = mapped_column(JsonDocument, nullable=True)
    challenge_result: Mapped[dict[str, Any] | None] = mapped_column(JsonDocument, nullable=True)
    workflow: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    profile_version: Mapped[int] = mapped_column(Integer, nullable=False)
    profile_snapshot: Mapped[dict[str, Any]] = mapped_column(JsonDocument, nullable=False)
    evidence_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    request_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    event_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    trace_seq: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(
            ["idea_id", "idea_version"],
            ["idea_versions.idea_id", "idea_versions.version"],
            name="fk_runs_idea_version",
        ),
        UniqueConstraint("user_id", "idempotency_key", name="uq_runs_user_idempotency"),
        Index("ix_runs_user_created", "user_id", "created_at"),
        Index("ix_runs_idea", "idea_id", "idea_version"),
    )


class RunControlRow(Base):
    __tablename__ = "run_controls"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    limits: Mapped[dict[str, Any]] = mapped_column(JsonDocument, nullable=False)
    reserved: Mapped[dict[str, Any]] = mapped_column(JsonDocument, nullable=False)
    approval: Mapped[dict[str, Any] | None] = mapped_column(JsonDocument)
    approval_status: Mapped[str | None] = mapped_column(String(16))
    approval_expiry: Mapped[datetime | None] = mapped_column(UtcDateTime)
    root_step: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (Index("ix_run_controls_approval", "approval_status", "approval_expiry"),)


class RunEventRow(Base):
    __tablename__ = "run_events"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    sequence: Mapped[int] = mapped_column(Integer, primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JsonDocument, nullable=False)


class TraceRow(Base):
    __tablename__ = "trace_records"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    step_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JsonDocument, nullable=False)


class ReplayRow(Base):
    __tablename__ = "replay_records"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    expires_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False, index=True)
    payload: Mapped[str | None] = mapped_column(Text)


class VerdictRow(Base):
    __tablename__ = "verdicts"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True)
    idea_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    idea_version: Mapped[int] = mapped_column(Integer, nullable=False)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JsonDocument, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, nullable=False)

    evaluation: Mapped[dict[str, Any] | None] = mapped_column(JsonDocument, nullable=True)

    __table_args__ = (Index("ix_verdicts_idea", "idea_id", "idea_version"),)
