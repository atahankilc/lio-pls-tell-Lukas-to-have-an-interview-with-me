"""Runtime tables."""
from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.models import Json, now


class Turn(Base):
    """One wake of one agent: what triggered it, what it cost, what it concluded."""

    __tablename__ = "turns"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agent_id: Mapped[str] = mapped_column(String(64), index=True)
    agent_version: Mapped[int] = mapped_column(Integer, default=1)
    trigger: Mapped[str] = mapped_column(String(16))  # message | duty | wake | experiment
    status: Mapped[str] = mapped_column(String(16), default="running")  # running | ok | error | max_steps | budget
    model: Mapped[str] = mapped_column(String(100), default="")
    tier: Mapped[str] = mapped_column(String(16), default="")
    case_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    thread_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    input_text: Mapped[str] = mapped_column(Text, default="")  # what the agent was shown as new
    summary: Mapped[str] = mapped_column(Text, default="")  # the agent's closing words
    error: Mapped[str] = mapped_column(Text, default="")
    llm_calls: Mapped[int] = mapped_column(Integer, default=0)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    tool_errors: Mapped[int] = mapped_column(Integer, default=0)
    tools_used: Mapped[list] = mapped_column(Json, default=list)
    # Every tool call of the turn: [{name, input, ok, result (first 2000 chars)}].
    tool_call_log: Mapped[list] = mapped_column(Json, default=list)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    trace_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    dry_run: Mapped[bool] = mapped_column(default=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DutyRun(Base):
    """When each standing duty of each agent last ran."""

    __tablename__ = "duty_runs"
    agent_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    duty_key: Mapped[str] = mapped_column(String(64), primary_key=True)  # hash of the instruction
    last_run: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Objective(Base):
    """What the company is trying to achieve right now. The CEO owns the list; owners keep their rows true.

    This is the answer to "what is the company doing, and what is it waiting for".
    """

    __tablename__ = "objectives"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(300))
    why: Mapped[str] = mapped_column(Text, default="")  # the value for the customer
    owner_agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="active")  # proposed | active | waiting | done | dropped
    progress: Mapped[str] = mapped_column(Text, default="")  # where it stands, in one or two sentences
    next_step: Mapped[str] = mapped_column(Text, default="")
    waiting_for: Mapped[str] = mapped_column(Text, default="")  # who or what, and until when
    case_ids: Mapped[list] = mapped_column(Json, default=list)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)
