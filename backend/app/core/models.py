"""Core tables shared by every module.

Other modules add their own tables in `app/<module>/models.py` on the same Base.
There are no migrations: tables are created at startup. If you change a column on
an existing table during development, drop the table (or `make reset-db`).
"""
from datetime import UTC, datetime

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base

Json = JSON().with_variant(JSONB, "postgresql")


def now() -> datetime:
    return datetime.now(UTC)


class Customer(Base):
    """A manufacturer we serve. Acme is the first row, not a special case."""

    __tablename__ = "customers"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # slug
    name: Mapped[str] = mapped_column(String(200))
    workspace_path: Mapped[str] = mapped_column(String(500))  # folder with the customer's files
    profile: Mapped[dict] = mapped_column(Json, default=dict)  # what agents have learned at company level
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Agent(Base):
    """An employee. An agent IS this row: change the row and the agent changes."""

    __tablename__ = "agents"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # slug, e.g. "ceo", "contract-analyst-1"
    name: Mapped[str] = mapped_column(String(100))  # display name
    title: Mapped[str] = mapped_column(String(200))  # job title shown in the UI
    role: Mapped[str] = mapped_column(String(64))  # free text role key, e.g. "ceo", "contract_analyst"
    system_prompt: Mapped[str] = mapped_column(Text)
    tier: Mapped[str] = mapped_column(String(16), default="mid")  # senior | mid | junior
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)  # "provider:model" override of the tier
    effort: Mapped[str | None] = mapped_column(String(16), nullable=True)  # low | medium | high
    max_steps: Mapped[int | None] = mapped_column(Integer, nullable=True)  # None: the tier default
    tools: Mapped[list] = mapped_column(Json, default=list)  # tool names this agent may call
    duties: Mapped[list] = mapped_column(Json, default=list)  # [{"instruction": str, "every_minutes": int}]
    scope: Mapped[dict] = mapped_column(Json, default=dict)  # e.g. {"customer": "acme", "supplier": "..."}
    manager_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    appearance: Mapped[dict] = mapped_column(Json, default=dict)  # for the 3D world: {"accessory": "...", "color": "..."}
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | paused | fired
    location: Mapped[str] = mapped_column(String(100), default="hq")  # see docs/architecture.md, Locations
    activity: Mapped[str] = mapped_column(String(300), default="")  # one line: what it is doing right now
    version: Mapped[int] = mapped_column(Integer, default=1)  # bumped on every config change
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class AgentVersion(Base):
    """History of an agent's config, so performance can be compared per version."""

    __tablename__ = "agent_versions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agent_id: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[int] = mapped_column(Integer)
    snapshot: Mapped[dict] = mapped_column(Json)  # full config at that version
    reason: Mapped[str] = mapped_column(Text, default="")  # why it changed, with evidence
    changed_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Message(Base):
    """Agent to agent, and human to agent. One table, one inbox per agent."""

    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    thread_id: Mapped[str] = mapped_column(String(64), index=True)
    from_id: Mapped[str] = mapped_column(String(64), index=True)  # agent id, or "human", or "system"
    to_id: Mapped[str] = mapped_column(String(64), index=True)  # agent id or "human"
    kind: Mapped[str] = mapped_column(String(16), default="chat")  # chat | task | report | wake
    body: Mapped[str] = mapped_column(Text)
    meta: Mapped[dict] = mapped_column(Json, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Memory(Base):
    """What agents know. agent_id NULL = shared company knowledge base."""

    __tablename__ = "memories"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    agent_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    subject: Mapped[str] = mapped_column(String(200), index=True)  # what it is about, e.g. "supplier:<id>", "person:<name>", "skill:contracts"
    kind: Mapped[str] = mapped_column(String(32), default="fact")  # fact | lesson | preference | contact_note
    content: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(300), default="")  # file path, email id, case id
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Case(Base):
    """A unit of procurement work for a customer. One owner, the only writer; it ends in a resolution.

    The lifecycle and exit rules are in docs/architecture.md (Operating model). `status` is derived
    from `stage` and `waiting_on` by app.runtime.cases; agents never set it.
    """

    __tablename__ = "cases"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    type: Mapped[str] = mapped_column(String(64))  # a key in the case_types registry
    title: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(32), default="open")  # derived: open | waiting_* | resolved | dropped
    stage: Mapped[str] = mapped_column(String(16), default="evidenced")  # detected ... closed
    owner_agent_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    subject: Mapped[dict] = mapped_column(Json, default=dict)  # entity references found in the data
    evidence: Mapped[list] = mapped_column(Json, default=list)  # [{"source": path, "quote": str, ...}]
    summary: Mapped[str] = mapped_column(Text, default="")
    value_amount: Mapped[float | None] = mapped_column(nullable=True)  # money at stake
    value_currency: Mapped[str | None] = mapped_column(String(8), nullable=True)
    next_action: Mapped[str] = mapped_column(Text, default="")
    next_action_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    waiting_on: Mapped[str] = mapped_column(String(16), default="")  # "" | supplier | decision | customer | data
    wait_reason: Mapped[str] = mapped_column(Text, default="")
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution: Mapped[str] = mapped_column(String(64), default="")
    closing_proof: Mapped[dict] = mapped_column(Json, default=dict)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    detector_key: Mapped[str | None] = mapped_column(String(300), nullable=True, index=True)  # set when a detector opened it
    idle_wakes: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class Approval(Base):
    """A decision request to a named person at the customer. Agents request; the person decides by mail.

    Kept under its old name because the UI, the timeline and the events use it.
    """

    __tablename__ = "approvals"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[int | None] = mapped_column(ForeignKey("cases.id"), nullable=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    requested_by: Mapped[str] = mapped_column(String(64))
    approver: Mapped[str] = mapped_column(String(200))  # display: the decider's name
    decider_name: Mapped[str] = mapped_column(String(200), default="")
    decider_address: Mapped[str] = mapped_column(String(320), default="")
    basis: Mapped[str] = mapped_column(Text, default="")  # why this person decides
    topic: Mapped[str] = mapped_column(String(300), default="")
    question: Mapped[str] = mapped_column(Text)  # the rendered request
    options: Mapped[list] = mapped_column(Json, default=list)  # [{"key", "action", "effect"}]
    recommended: Mapped[str] = mapped_column(String(8), default="")
    why_now: Mapped[str] = mapped_column(Text, default="")
    after_reply: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[list] = mapped_column(Json, default=list)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mail_thread_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    # D-038: decision requests to one person wait briefly and go out together as one numbered list
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    batch_item: Mapped[int | None] = mapped_column(Integer, nullable=True)  # its number in that list
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | decided | redirected | withdrawn
    chosen: Mapped[str] = mapped_column(String(16), default="")
    decided_by: Mapped[str] = mapped_column(String(200), default="")
    decision_email_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    answer: Mapped[str] = mapped_column(Text, default="")  # the decider's words (quote)
    # D-054: "app" = waits for a person in the case panel; "mail" = sent to the decider by mail
    channel: Mapped[str] = mapped_column(String(8), default="mail")
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # the turn that asked
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Event(Base):
    """Append-only log of everything that happens. The UI is a view of this."""

    __tablename__ = "events"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    type: Mapped[str] = mapped_column(String(64), index=True)
    agent_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload: Mapped[dict] = mapped_column(Json, default=dict)
