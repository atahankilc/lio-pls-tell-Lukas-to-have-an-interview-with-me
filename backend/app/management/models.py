"""Management tables: the evaluator registry, what evaluators scored, reviews, experiments."""
from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.models import Json, now


class Evaluator(Base):
    """One way of measuring an agent's work. Created by the system, the CEO or a colleague."""

    __tablename__ = "evaluators"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)  # also the Langfuse score name: what is measured
    kind: Mapped[str] = mapped_column(String(8))  # code | judge
    description: Mapped[str] = mapped_column(Text, default="")
    applies_to: Mapped[str] = mapped_column(String(16), default="turn")  # turn | case | email: what it looks at
    target_role: Mapped[str | None] = mapped_column(String(64), nullable=True)  # None = every role
    target_agent: Mapped[str | None] = mapped_column(String(64), nullable=True)  # None = every agent
    check_name: Mapped[str | None] = mapped_column(String(64), nullable=True)  # kind=code: key in CODE_CHECKS
    prompt: Mapped[str] = mapped_column(Text, default="")  # kind=judge: the rubric
    tier: Mapped[str] = mapped_column(String(16), default="junior")  # kind=judge: model tier of the judge
    active: Mapped[bool] = mapped_column(default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)  # bumped when the prompt or check changes
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class EvaluatorRun(Base):
    """One evaluator applied to one turn. Makes the runner idempotent and mirrors the
    Langfuse score locally (reports still work when Langfuse is unreachable)."""

    __tablename__ = "evaluator_runs"
    __table_args__ = (UniqueConstraint("evaluator", "evaluator_version", "subject_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    evaluator: Mapped[str] = mapped_column(String(64), index=True)
    evaluator_version: Mapped[int] = mapped_column(Integer, default=1)
    subject_key: Mapped[str] = mapped_column(String(80), index=True)  # trace id, or "turn-<id>" when untraced
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    turn_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    agent_id: Mapped[str] = mapped_column(String(64), index=True)
    agent_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    value: Mapped[float | None] = mapped_column(Float, nullable=True)  # None = not applicable to this turn
    comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Review(Base):
    """A performance review: the verdict, the numbers behind it and what was decided."""

    __tablename__ = "reviews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subject_agent: Mapped[str] = mapped_column(String(64), index=True)
    subject_version: Mapped[int | None] = mapped_column(Integer, nullable=True)  # config version reviewed
    reviewer: Mapped[str] = mapped_column(String(64), default="ceo")
    verdict: Mapped[str] = mapped_column(Text)
    metrics: Mapped[dict] = mapped_column(Json, default=dict)  # what the reviewer cited
    measured: Mapped[dict] = mapped_column(Json, default=dict)  # snapshot taken by code at review time
    decision: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ExperimentRecord(Base):
    """An offline comparison of a candidate config against the live one on a dataset."""

    __tablename__ = "experiment_records"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agent_id: Mapped[str] = mapped_column(String(64), index=True)
    agent_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dataset: Mapped[str] = mapped_column(String(200), default="")
    candidate: Mapped[dict] = mapped_column(Json, default=dict)  # the config changes that were tried
    result: Mapped[dict] = mapped_column(Json, default=dict)  # arms, comparison, caveats, links
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ChangeAttempt(Base):
    """One attempt to improve the company: a hire, a config change or a firing, with why it was
    made and what it was predicted to do. Append-only: attempts that made things worse or were
    reverted stay, so nobody repeats them unknowingly. What actually happened is computed from
    the measurements of the version the change produced."""

    __tablename__ = "change_attempts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agent_id: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(8))  # hire | update | fire
    from_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    to_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    changes: Mapped[dict] = mapped_column(Json, default=dict)  # {field: [old, new]}; long texts as fingerprints
    reason: Mapped[str] = mapped_column(Text, default="")
    problem: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)  # recurring problem label
    expected_effect: Mapped[str] = mapped_column(Text, default="")  # the prediction, made before testing
    expected_metric: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expected_direction: Mapped[str | None] = mapped_column(String(8), nullable=True)  # up | down | same
    measured_before: Mapped[dict] = mapped_column(Json, default=dict)
    made_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class RolePlaybook(Base):
    """What a role has learned (D-067): working rules the overseer adopted after an experiment showed they help.
    Shared by every agent of the role, new hires included, and kept apart from the role template, so a template
    sync never overwrites it. Versions are never edited; the newest active one is in force."""

    __tablename__ = "role_playbooks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    role: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    text: Mapped[str] = mapped_column(Text, default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    experiment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the experiment that justified it
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (UniqueConstraint("role", "version", name="uq_role_playbook_version"),)
