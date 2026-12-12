"""Tables of the detection layer (D-032): entity mappings, detector registry, findings, worker runs."""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.models import Json, now


class EntityMapping(Base):
    """How one customer's tables become one canonical view cv_<entity>."""

    __tablename__ = "entity_mappings"
    __table_args__ = (UniqueConstraint("customer_id", "entity", name="uq_entity_mapping"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    entity: Mapped[str] = mapped_column(String(64))
    sql: Mapped[str] = mapped_column(Text, default="")  # the view body as created
    sources: Mapped[list] = mapped_column(Json, default=list)  # table names used
    fingerprint: Mapped[str] = mapped_column(String(64), default="")  # of the source tables when mapped
    status: Mapped[str] = mapped_column(String(16), default="ok")  # ok | partial | failed | none
    checks: Mapped[dict] = mapped_column(Json, default=dict)  # fill rates, join share, rows
    notes: Mapped[list] = mapped_column(Json, default=list)  # why columns are empty, what was left out
    model: Mapped[str] = mapped_column(String(100), default="")
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    mapped_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Detector(Base):
    __tablename__ = "detectors"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)  # None = portable
    case_type: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(Text, default="")
    requires: Mapped[list] = mapped_column(Json, default=list)
    params: Mapped[dict] = mapped_column(Json, default=dict)
    sql: Mapped[str] = mapped_column(Text)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str] = mapped_column(String(64), default="seed")


class DetectorFinding(Base):
    """One finding of one run; what step 4 scores detectors on."""

    __tablename__ = "detector_findings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    run_id: Mapped[str] = mapped_column(String(40), index=True)
    detector: Mapped[str] = mapped_column(String(64), index=True)
    dedupe_key: Mapped[str] = mapped_column(String(300), index=True)
    title: Mapped[str] = mapped_column(String(300), default="")
    amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(8), default="")
    data: Mapped[dict] = mapped_column(Json, default=dict)
    case_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    outcome: Mapped[str] = mapped_column(String(16), default="")  # opened | updated | unchanged | dismissed | deferred
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class WorkerRun(Base):
    __tablename__ = "worker_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    parent_agent_id: Mapped[str] = mapped_column(String(64), index=True)
    parent_turn_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    case_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    objective: Mapped[str] = mapped_column(Text)
    tier: Mapped[str] = mapped_column(String(16), default="junior")
    status: Mapped[str] = mapped_column(String(16), default="running")  # running | done | failed | capped | timeout
    steps: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    result: Mapped[dict] = mapped_column(Json, default=dict)
    unverified: Mapped[int] = mapped_column(Integer, default=0)  # cited quotes not found in their document
    error: Mapped[str] = mapped_column(Text, default="")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
