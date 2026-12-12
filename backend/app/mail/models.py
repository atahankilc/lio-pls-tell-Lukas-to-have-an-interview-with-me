"""Mail tables. Full message bodies live here; events carry previews only."""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.models import now


class MailInbox(Base):
    """An inbox we send from and read. agent_id NULL = the shared company inbox."""

    __tablename__ = "mail_inboxes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32))
    provider_inbox_id: Mapped[str] = mapped_column(String(300), unique=True)
    address: Mapped[str] = mapped_column(String(320))
    display_name: Mapped[str] = mapped_column(String(200), default="")
    agent_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    # Inbound mail older than this has been stored already (the poller's cursor).
    cursor_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class MailThread(Base):
    """One conversation with one person at a supplier or at the customer."""

    __tablename__ = "mail_threads"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    inbox_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # mail_inboxes.id
    provider_thread_id: Mapped[str | None] = mapped_column(String(300), index=True, nullable=True)
    counterpart_address: Mapped[str] = mapped_column(String(320), index=True)
    counterpart_name: Mapped[str] = mapped_column(String(200), default="")
    kind: Mapped[str] = mapped_column(String(16), default="unknown")  # supplier | customer | unknown
    party_key: Mapped[str] = mapped_column(String(100), default="")
    place_id: Mapped[str | None] = mapped_column(String(120), index=True, nullable=True)
    owner_agent_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)
    case_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    subject: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(16), default="waiting")  # waiting (for them) | replied (our move) | closed
    intent: Mapped[str] = mapped_column(String(32), default="")  # the last outgoing mail's intent (D-023)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class MailMessage(Base):
    __tablename__ = "mail_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    thread_id: Mapped[int] = mapped_column(Integer, index=True)  # mail_threads.id
    direction: Mapped[str] = mapped_column(String(4))  # out | in
    provider_message_id: Mapped[str | None] = mapped_column(String(500), unique=True, nullable=True)
    provider_thread_id: Mapped[str | None] = mapped_column(String(300), nullable=True)
    from_address: Mapped[str] = mapped_column(String(320))
    to_address: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(500), default="")
    text: Mapped[str] = mapped_column(Text, default="")
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)  # sent or received
    agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # who sent it (out)
    read_by_agent: Mapped[bool] = mapped_column(Boolean, default=False)  # an agent has seen it (in)
    auto_reply: Mapped[bool] = mapped_column(Boolean, default=False)  # out of office, delivery failure (in)
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False)  # stored but never handed to the provider


class MailDraft(Base):
    """An outgoing mail held for a person (D-054: the intent's policy says hold, or MAIL_REQUIRE_APPROVAL). It passed the gate."""

    __tablename__ = "mail_drafts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    op: Mapped[str] = mapped_column(String(8))  # send | reply
    intent: Mapped[str] = mapped_column(String(32), default="")  # cleared by the gate when drafted
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending | approved | rejected
    agent_id: Mapped[str] = mapped_column(String(64), index=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    thread_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)  # the thread replied in, or created
    to_address: Mapped[str] = mapped_column(String(320))
    to_name: Mapped[str] = mapped_column(String(200), default="")
    party_kind: Mapped[str] = mapped_column(String(16), default="")
    party_key: Mapped[str] = mapped_column(String(100), default="")
    case_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    subject: Mapped[str] = mapped_column(String(500), default="")
    body: Mapped[str] = mapped_column(Text)  # what the agent wrote
    text: Mapped[str] = mapped_column(Text)  # what goes out: body plus signature
    message_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # mail_messages.id once sent
    # D-054: what the agent wrote, kept when the person edits before sending; why they edited or rejected
    original_subject: Mapped[str] = mapped_column(String(500), default="")
    original_body: Mapped[str] = mapped_column(Text, default="")
    edited: Mapped[bool] = mapped_column(Boolean, default=False)
    offer: Mapped[bool] = mapped_column(Boolean, default=False)  # a price offer: no grant lets it go (D-057)
    reason: Mapped[str] = mapped_column(String(32), default="")  # wrong_facts | wrong_person | commits_too_much | tone | not_needed | polish | other
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # the turn that wrote it
    check_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # mail_checks.id of the check that cleared it
    decided_by: Mapped[str] = mapped_column(String(64), default="")
    note: Mapped[str] = mapped_column(Text, default="")  # the human's reason or instruction
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
