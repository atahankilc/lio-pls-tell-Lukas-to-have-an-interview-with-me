"""Knowledge tables. Every row has customer_id and a source; nothing is deleted or edited in place."""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, engine
from app.core.models import Json, now


class DocType(Base):
    """Document-type registry: data, not code. customer_id NULL = portable."""

    __tablename__ = "doc_types"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    description: Mapped[str] = mapped_column(Text, default="")
    record: Mapped[str] = mapped_column(Text, default="")  # what one record is, e.g. "one per order line"
    fields: Mapped[list] = mapped_column(Json, default=list)  # field names; they become SQL columns
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | proposed
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str] = mapped_column(String(64), default="seed")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Document(Base):
    """One row per file version, read once at ingestion."""

    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    path: Mapped[str] = mapped_column(String(500), index=True)
    checksum: Mapped[str] = mapped_column(String(64), index=True)
    kind: Mapped[str] = mapped_column(String(16), default="")  # pdf | image | text | sheet | docx
    doc_type: Mapped[str] = mapped_column(String(64), default="", index=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    summary_en: Mapped[str] = mapped_column(Text, default="")
    text: Mapped[str] = mapped_column(Text, default="")
    identifiers: Mapped[dict] = mapped_column(Json, default=dict)  # {"orders": [...], "parts": [...], ...}
    pages: Mapped[int] = mapped_column(Integer, default=0)
    via: Mapped[str] = mapped_column(String(16), default="")  # text | vision | table
    status: Mapped[str] = mapped_column(String(16), default="indexed")  # indexed | failed
    error: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[list] = mapped_column(Json, default=list)
    current: Mapped[bool] = mapped_column(Boolean, default=True)  # False once a newer version of the path exists
    model: Mapped[str] = mapped_column(String(100), default="")
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    indexed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class DocRecord(Base):
    """A typed row extracted from a document (one per line item, clause, notice ...)."""

    __tablename__ = "doc_records"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    document_id: Mapped[int] = mapped_column(Integer, index=True)
    doc_type: Mapped[str] = mapped_column(String(64), index=True)
    page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fields: Mapped[dict] = mapped_column(Json, default=dict)
    quote: Mapped[str] = mapped_column(Text, default="")
    quote_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class _Versioned:
    source: Mapped[str] = mapped_column(String(500))
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    superseded_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    recorded_by: Mapped[str] = mapped_column(String(64), default="")
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Person(_Versioned, Base):
    __tablename__ = "persons"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(200))
    email: Mapped[str] = mapped_column(String(320), default="", index=True)
    phone: Mapped[str] = mapped_column(String(64), default="")
    party_kind: Mapped[str] = mapped_column(String(16), default="customer")  # customer | supplier
    party_key: Mapped[str] = mapped_column(String(100), default="")
    org_unit: Mapped[str] = mapped_column(String(200), default="")


class Position(_Versioned, Base):
    __tablename__ = "positions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(200))
    role_key: Mapped[str] = mapped_column(String(64), default="", index=True)  # e.g. head_of_procurement
    holder_person_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # NULL = vacant
    deputy_position_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    reports_to_position_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class AuthorityRule(_Versioned, Base):
    __tablename__ = "authority_rules"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    action_type: Mapped[str] = mapped_column(String(64), index=True)  # e.g. price_change, supplier_release
    category: Mapped[str] = mapped_column(String(100), default="")
    min_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(8), default="")
    position_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    role_key: Mapped[str] = mapped_column(String(64), default="")
    joint_with_position_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_exception_route: Mapped[bool] = mapped_column(Boolean, default=False)
    clause: Mapped[str] = mapped_column(Text, default="")


class Claim(_Versioned, Base):
    """Something learned about an entity, with validity, provenance and trust (replaces free-text notes)."""

    __tablename__ = "claims"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    subject_kind: Mapped[str] = mapped_column(String(32))  # supplier | person | part | contract | order | customer
    subject_key: Mapped[str] = mapped_column(String(200), index=True)
    kind: Mapped[str] = mapped_column(String(32))  # authority | contract_term | availability | behaviour | safety | cost | note
    statement: Mapped[str] = mapped_column(Text)
    criticality: Mapped[int] = mapped_column(Integer, default=1)  # set at write time from kind
    trust: Mapped[str] = mapped_column(String(32))  # system | customer_staff | supplier | agent_inference
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    source_kind: Mapped[str] = mapped_column(String(32), default="")  # document | mail | data | trace | human
    status: Mapped[str] = mapped_column(String(16), default="active")  # active | superseded | expired


def create_search_index() -> None:
    """Full-text index over documents (Postgres only)."""
    if engine.dialect.name != "postgresql":
        return
    with engine.begin() as c:
        c.execute(text("CREATE INDEX IF NOT EXISTS documents_fts ON documents USING GIN "
                       "(to_tsvector('simple', coalesce(summary_en, '') || ' ' || coalesce(text, '')))"))
