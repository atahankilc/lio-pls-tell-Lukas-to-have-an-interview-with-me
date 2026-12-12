"""Which cases a person steered by hand (user, D-063).

A hint (inbox.hint) is a founder's or customer person's line to a case owner. It is a legitimate human-in-the-loop
channel, but a result reached after one is not the agents' own. Turns on such cases carry the Langfuse tag
`founder-hint`, and the plan counts closes after a hint apart from closes the agents reached alone."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from app.core.db import session
from app.core.models import Event

TAG = "founder-hint"


def first_hints(case_ids: list[int] | None = None) -> dict[int, datetime]:
    """Case id -> time of its first hint."""
    with session() as s:
        rows = s.execute(select(Event.payload, Event.ts).where(Event.type == "case.hinted")).all()
    out: dict[int, datetime] = {}
    for payload, ts in rows:
        try:
            cid = int((payload or {}).get("case_id"))
        except (TypeError, ValueError):
            continue
        if case_ids is not None and cid not in case_ids:
            continue
        if cid not in out or ts < out[cid]:
            out[cid] = ts
    return out


def hinted(case_ids: list[int]) -> list[int]:
    """The ones among these cases a person has hinted."""
    ids = [c for c in case_ids if c]
    return sorted(first_hints(ids)) if ids else []
