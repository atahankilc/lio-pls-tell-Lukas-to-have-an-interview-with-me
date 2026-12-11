"""Workspace tables: what files a customer has, and what reading them has cost us."""
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.models import Json, now


class WorkspaceFile(Base):
    """One file in a customer's workspace, with the checksum we last saw."""

    __tablename__ = "workspace_files"
    __table_args__ = (UniqueConstraint("customer_id", "path", name="uq_workspace_files_customer_path"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    path: Mapped[str] = mapped_column(String(1000))  # relative to the workspace root, forward slashes
    sha256: Mapped[str] = mapped_column(String(64))
    bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    mtime_ns: Mapped[int] = mapped_column(BigInteger, default=0)  # lets us skip re-hashing untouched files
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_changed: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DocumentCache(Base):
    """Result of reading or extracting from a document, so each is paid for once."""

    __tablename__ = "document_cache"
    __table_args__ = (UniqueConstraint("customer_id", "sha256", "kind", "key", name="uq_document_cache_key"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    sha256: Mapped[str] = mapped_column(String(64), index=True)  # of the file content
    kind: Mapped[str] = mapped_column(String(16))  # read | extract
    key: Mapped[str] = mapped_column(String(64))  # hash of the request (question, pages, schema, tier)
    path: Mapped[str] = mapped_column(String(1000), default="")  # where the file was when first read
    request: Mapped[dict] = mapped_column(Json, default=dict)
    result: Mapped[str] = mapped_column(Text)
    meta: Mapped[dict] = mapped_column(Json, default=dict)  # how it was read: source kinds, pages, notes
    model: Mapped[str] = mapped_column(String(100), default="")  # empty when no model was needed
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class WorkspaceOpen(Base):
    """An agent opened a file: read it as a document or loaded it as a table.

    One row per file version (sha256) and way of opening, so the coverage view can tell
    files agents have looked at from files that are new or changed since."""

    __tablename__ = "workspace_opens"
    __table_args__ = (UniqueConstraint("customer_id", "path", "sha256", "how", name="uq_workspace_opens"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    path: Mapped[str] = mapped_column(String(1000))
    sha256: Mapped[str] = mapped_column(String(64))
    how: Mapped[str] = mapped_column(String(16))  # read | extract | table
    agent_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # who opened it first
    count: Mapped[int] = mapped_column(Integer, default=1)
    first_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
