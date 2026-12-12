"""Eval tables (D-033): gold items with labels, judge calibrations, daily outcome snapshots."""
from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.models import Json, now


class GoldItem(Base):
    """One piece of work with a label, for one judge. `input` is exactly what the judge reads."""

    __tablename__ = "gold_items"
    __table_args__ = (UniqueConstraint("judge", "key", name="uq_gold_item"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    judge: Mapped[str] = mapped_column(String(64), index=True)  # mail_check | finding_supported
    key: Mapped[str] = mapped_column(String(200))  # stable: where the item came from
    input: Mapped[str] = mapped_column(Text)
    label: Mapped[str | None] = mapped_column(String(8), nullable=True)  # pass | fail | None = not labelled yet
    labeler: Mapped[str] = mapped_column(String(16), default="")  # human | dev-review | mutation | outcome
    note: Mapped[str] = mapped_column(Text, default="")  # why: the reviewer's note, the mutation applied
    split: Mapped[str] = mapped_column(String(8), default="dev")  # dev | heldout, fixed by the key's hash
    source: Mapped[str] = mapped_column(String(32), default="")  # mail_draft | mail_check | case | mutation
    meta: Mapped[dict] = mapped_column(Json, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class JudgeCalibration(Base):
    """A judge version measured on the held-out gold items."""

    __tablename__ = "judge_calibrations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    judge: Mapped[str] = mapped_column(String(64), index=True)
    version: Mapped[str] = mapped_column(String(32))
    split: Mapped[str] = mapped_column(String(8), default="heldout")
    n_fail: Mapped[int] = mapped_column(Integer, default=0)  # items labelled fail
    n_pass: Mapped[int] = mapped_column(Integer, default=0)
    tpr: Mapped[float | None] = mapped_column(Float, nullable=True)  # bad items the judge failed
    tnr: Mapped[float | None] = mapped_column(Float, nullable=True)  # good items the judge passed
    tpr_low: Mapped[float | None] = mapped_column(Float, nullable=True)  # 95 % Wilson lower bounds
    tnr_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    calibrated: Mapped[bool] = mapped_column(Boolean, default=False)
    by_labeler: Mapped[dict] = mapped_column(Json, default=dict)  # the same numbers per label source
    detail: Mapped[dict] = mapped_column(Json, default=dict)  # per item: label, verdict, reason
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    experiment_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class OutcomeSnapshot(Base):
    """The outcome funnel of one customer on one day, so trends survive restarts and resets."""

    __tablename__ = "outcome_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    customer_id: Mapped[str] = mapped_column(String(64), index=True)
    day: Mapped[str] = mapped_column(String(10), index=True)  # YYYY-MM-DD
    data: Mapped[dict] = mapped_column(Json, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
