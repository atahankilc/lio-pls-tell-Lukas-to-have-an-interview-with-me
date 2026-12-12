"""Runtime tables."""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text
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
    # What the briefing injected (step 2): {"claims": [ids], "documents": [ids]}.
    context_refs: Mapped[dict] = mapped_column(Json, default=dict)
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


class CaseType(Base):
    """The case-type registry: how a kind of case ends. Data, not code; seeded from seeds/case_types.json."""

    __tablename__ = "case_types"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # NULL = portable
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    resolutions: Mapped[list] = mapped_column(Json, default=list)  # [{"code", "label", "proof": decision|evidence|either}]
    decider_roles: Mapped[list] = mapped_column(Json, default=list)
    closing_evidence: Mapped[str] = mapped_column(Text, default="")
    ask_supplier_for: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | proposed
    version: Mapped[int] = mapped_column(Integer, default=1)
    source: Mapped[str] = mapped_column(String(64), default="seed")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ActionPolicy(Base):
    """Autonomy tier per mail intent (D-023). customer_id NULL = the default for every customer."""

    __tablename__ = "action_policies"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    intent: Mapped[str] = mapped_column(String(32))
    tier: Mapped[int] = mapped_column(Integer)
    # D-054: the mail passes every check, then waits for a person in the case panel before it goes out
    hold: Mapped[bool] = mapped_column(Boolean, default=False)
    set_by: Mapped[str] = mapped_column(String(64), default="seed")
    reason: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class MailCheck(Base):
    """Every send decision: hard checks and the clean-context checker. Eval material."""

    __tablename__ = "mail_checks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agent_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    case_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    thread_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    intent: Mapped[str] = mapped_column(String(32))
    tier: Mapped[int] = mapped_column(Integer)
    to_address: Mapped[str] = mapped_column(String(320), default="")
    party_kind: Mapped[str] = mapped_column(String(16), default="")
    subject: Mapped[str] = mapped_column(String(500), default="")
    body: Mapped[str] = mapped_column(Text, default="")
    stage: Mapped[str] = mapped_column(String(16))  # hard | checker
    verdict: Mapped[str] = mapped_column(String(8))  # pass | fail
    input_text: Mapped[str] = mapped_column(Text, default="")  # what the checker read (D-033: replayable for calibration)
    checks: Mapped[dict] = mapped_column(Json, default=dict)
    reasons: Mapped[str] = mapped_column(Text, default="")
    checker_version: Mapped[str] = mapped_column(String(32), default="")
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class LLMCall(Base):
    """Every paid model call, whoever made it: agent turns, intake, mapping, workers, checkers, judges.

    The money ledger. Turns keep their own cost too; spend totals come from here, so work done
    outside agent turns (intake reading files, the mail checker, judges) is not missed."""

    __tablename__ = "llm_calls"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    provider: Mapped[str] = mapped_column(String(32), default="")
    model: Mapped[str] = mapped_column(String(100), default="")
    name: Mapped[str] = mapped_column(String(100), default="", index=True)  # the generation name, e.g. ingest-document
    agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)


class AutonomyGrant(Base):
    """A person says mail in this scope no longer waits for them (D-055): a case, a supplier, a person we write to,
    an agent, or a whole customer. Hard checks and the checker still run; price offers still wait."""

    __tablename__ = "autonomy_grants"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    scope: Mapped[str] = mapped_column(String(16))  # case | supplier | person | agent | customer
    key: Mapped[str] = mapped_column(String(320))  # case id, supplier key, address, agent id, customer id
    label: Mapped[str] = mapped_column(String(300), default="")
    granted_by: Mapped[str] = mapped_column(String(64), default="human")
    reason: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
