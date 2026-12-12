"""One-off revaluation of open cases opened under the old valuation (D-060).

Late-order cases opened before D-060 carry their whole order value, and a redefined detector no longer reports
them, so the detector run never revalues them. This gives them the same valuation a new finding gets
(`value_late_orders`): the projected stock-out shortfall of their parts, taken from the latest detector run's
shortage findings. A shortage that an open stock-shortage case already carries is not counted again. Open
order-terms mismatches (incoterm, drawing revision) lose the order value as their amount: a difference in terms is
not money at risk until someone prices it. The old amount stays in the evidence trail. Dry run unless `apply`.
"""

from __future__ import annotations

from sqlalchemy import func, select

from app.core.db import session
from app.core.models import Case, now
from app.detect.detectors import LATE_TYPES, SHORTAGE_TYPE, _nk, value_late_orders
from app.detect.models import DetectorFinding

TERMS_TYPES = ("terms_mismatch",)


def _parts(c: Case) -> str:
    subj = c.subject if isinstance(c.subject, dict) else {}
    p = subj.get("part") or subj.get("parts") or ""
    return ", ".join(p) if isinstance(p, list) else str(p)


def latest_shortages(customer_id: str) -> tuple[list[dict], bool]:
    """Shortage findings of the latest detector run, and whether that run had a shortage check at all."""
    with session() as s:
        run = s.scalar(select(func.max(DetectorFinding.run_id)).where(DetectorFinding.customer_id == customer_id))
        if run is None:
            return [], False
        rows = list(s.scalars(select(DetectorFinding).where(DetectorFinding.customer_id == customer_id,
                                                            DetectorFinding.run_id == run)))
    found = [dict(r.data or {}) for r in rows if (r.data or {}).get("case_type") == SHORTAGE_TYPE]
    return [f for f in found if f.get("amount")], bool(found)


def revalue_open(customer_id: str, *, apply: bool = False) -> list[dict]:
    shortages, ran = latest_shortages(customer_id)
    with session() as s:
        open_cases = list(s.scalars(select(Case).where(Case.customer_id == customer_id, Case.stage != "closed")
                                    .order_by(Case.id)))
    carried = {_nk(_parts(c)) for c in open_cases if c.type == SHORTAGE_TYPE}
    shortages = [f for f in shortages if _nk(f.get("part")) not in carried]
    late = [{"case_id": c.id, "case_type": c.type, "order_no": (c.subject or {}).get("order_no")
             or (c.subject or {}).get("order") or "", "part": _parts(c), "amount": c.value_amount,
             "currency": c.value_currency or "", "summary": ""} for c in open_cases if c.type in LATE_TYPES]
    value_late_orders(late + shortages, ran)
    changes = []
    for f in late:
        note = f["summary"].strip().removeprefix("(").removesuffix(")")
        if not f["part"]:
            value = f["order_value"]
            note = (f"order value {value:,.2f} {f['order_currency']}; " if value else "") + \
                "no money counted at risk: the case names no part, so its exposure is not known"
            f["amount"] = None
        if f["amount"] == f["order_value"] or (f["amount"] is None and f["order_value"] is None):
            continue
        changes.append({"case_id": f["case_id"], "old": f["order_value"], "old_currency": f["order_currency"],
                        "new": f["amount"], "new_currency": f["currency"] if f["amount"] is not None else None,
                        "note": note})
    for c in open_cases:
        if c.type in TERMS_TYPES and c.value_amount:
            changes.append({"case_id": c.id, "old": c.value_amount, "old_currency": c.value_currency or "",
                            "new": None, "new_currency": None,
                            "note": f"a difference in terms is not money at risk until it is priced; order value "
                                    f"{c.value_amount:,.2f} {c.value_currency or ''}".rstrip()})
    if apply:
        from app.runtime.decisions import emit_case
        for ch in changes:
            with session() as s:
                c = s.get(Case, ch["case_id"])
                c.value_amount = ch["new"]
                if ch["new_currency"]:
                    c.value_currency = ch["new_currency"]
                c.evidence = list(c.evidence or []) + [{
                    "source": "revalued:D-060", "at": now().isoformat(),
                    "quote": f"Amount at stake was {ch['old'] or 0:,.2f} {ch['old_currency']} (the order value); now "
                             + (f"{ch['new']:,.2f} {ch['new_currency']}" if ch["new"] is not None else "none")
                             + f": {ch['note']}"}]
                owner = c.owner_agent_id
            emit_case(ch["case_id"], owner)
    return changes
