"""Layer 3 (D-033): the outcome funnel, in code on the database, and a daily snapshot of it.

Each case is followed through the steps that move it toward a resolution: detected, owned, first
question sent, decision requested, decided, resolved. For each step: how many cases reached it and the
median time from the previous one. Money resolved is the value of cases closed with a real resolution,
per currency. Resolved cases are split by who ended them (D-039): "supplier" (closed on the supplier's own mail,
file or a data row), "enforced" (our position, carried out after the decider chose it, without the supplier's
agreement) and "decision" (the decider's choice alone, e.g. accept or waive). The daily snapshot goes to `outcome_snapshots` and to Langfuse as scores on one `outcomes`
trace per customer and day.
"""
import logging
from datetime import date
from statistics import median

from sqlalchemy import select

from app.core.db import session
from app.core.models import Approval, Case
from app.evals.models import OutcomeSnapshot

NOT_REAL = ("invalid", "duplicate")
# Bump when a step's definition changes: outcome_share_* scores carry it, so views never pool definitions (D-033).
FUNNEL_VERSION = 2  # 2: resolved_by split (D-039)
STEPS = ("detected", "owned", "first_question", "decision_requested", "decided", "resolved")


def resolved_by(c: Case) -> str:
    proof = c.closing_proof or {}
    if proof.get("kind") in ("recovery", "notice_and_recovery"):  # D-060
        return "supplier"
    if proof.get("kind") == "decision_and_notice":
        return "enforced"
    return "supplier" if proof.get("evidence") else "decision"


def by_state(cases: list[Case]) -> dict:
    """Where the cases stand, for the plan panel (user, D-060): being worked, waiting on someone, to watch, and how
    the closed ones ended. No money here: a figure is shown only when the supplier's evidence backs it."""
    out = {"open": 0, "waiting": {"customer": 0, "supplier": 0, "data": 0}, "watch": 0,
           "closed": {"supplier": 0, "enforced": 0, "decision": 0, "no_action": 0, "dropped": 0}}
    for c in cases:
        if c.stage == "closed":
            key = ("dropped" if c.resolution in NOT_REAL else "no_action" if c.resolution == "no_action"
                   else resolved_by(c))
            out["closed"][key] += 1
        elif c.status == "watch" or c.waiting_on == "watch":
            out["watch"] += 1
        elif c.waiting_on in ("customer", "decision"):
            out["waiting"]["customer"] += 1
        elif c.waiting_on in out["waiting"]:
            out["waiting"][c.waiting_on] += 1
        else:
            out["open"] += 1
    out["steered"] = steered(cases)
    return out


def steered(cases: list[Case]) -> dict:
    """Closes after a person's hint are not the agents' own (D-063): counted apart, with the cases still open that
    were hinted. A case closed before its first hint counts as the agents' own."""
    from app.runtime import hints
    first = hints.first_hints([c.id for c in cases])
    real = [c for c in cases if c.stage == "closed" and c.resolution not in NOT_REAL]
    after = [c for c in real if c.id in first and c.closed_at and c.closed_at >= first[c.id]]
    return {"closed_alone": len(real) - len(after), "closed_after_hint": len(after),
            "open_hinted": sum(1 for c in cases if c.stage != "closed" and c.id in first),
            "hinted_case_ids": sorted(first)}


def _hours(a, b) -> float | None:
    return round((b - a).total_seconds() / 3600, 2) if a and b and b >= a else None


def funnel(customer_id: str) -> dict:
    from app.mail.models import MailMessage, MailThread
    with session() as s:
        cases = list(s.scalars(select(Case).where(Case.customer_id == customer_id)))
        ids = [c.id for c in cases]
        aps = list(s.scalars(select(Approval).where(Approval.case_id.in_(ids or [-1]))))
        threads = {t.id: t.case_id for t in s.scalars(select(MailThread).where(MailThread.case_id.in_(ids or [-1])))}
        threads.update({a.mail_thread_id: a.case_id for a in aps if a.mail_thread_id})
        outs = list(s.scalars(select(MailMessage).where(MailMessage.direction == "out",
                                                        MailMessage.thread_id.in_(list(threads) or [-1]))
                              .order_by(MailMessage.at)))
    first_out: dict[int, object] = {}
    for m in outs:
        cid = threads.get(m.thread_id)
        if cid and cid not in first_out:
            first_out[cid] = m.at
    first_req = {}
    first_dec = {}
    for a in sorted(aps, key=lambda a: a.created_at):
        first_req.setdefault(a.case_id, a.created_at)
        if a.status == "decided" and a.decided_at:
            first_dec.setdefault(a.case_id, a.decided_at)
    reached = {k: 0 for k in STEPS}
    gaps: dict[str, list[float]] = {k: [] for k in STEPS[1:]}
    money: dict[str, float] = {}
    by: dict[str, int] = {"supplier": 0, "enforced": 0, "decision": 0}
    money_by: dict[str, dict[str, float]] = {k: {} for k in by}
    for c in cases:
        at = {"detected": c.created_at, "owned": c.created_at if c.owner_agent_id else None,
              "first_question": first_out.get(c.id), "decision_requested": first_req.get(c.id),
              "decided": first_dec.get(c.id),
              "resolved": (c.closed_at or c.updated_at) if c.stage == "closed" and c.resolution not in NOT_REAL else None}
        prev = None
        for k in STEPS:
            if at[k] is not None:
                reached[k] += 1
                if prev is not None and k in gaps:
                    h = _hours(prev, at[k])
                    if h is not None:
                        gaps[k].append(h)
                prev = at[k]
        if at["resolved"] is not None:
            who = resolved_by(c)
            by[who] += 1
            if c.value_amount:
                cur = c.value_currency or "?"
                money[cur] = round(money.get(cur, 0.0) + float(c.value_amount), 2)
                money_by[who][cur] = round(money_by[who].get(cur, 0.0) + float(c.value_amount), 2)
    from app.runtime import money as money_tiers
    return {"customer_id": customer_id, "cases": len(cases), "reached": reached,
            "median_hours_from_previous_step": {k: (median(v) if v else None) for k, v in gaps.items()},
            # money_resolved is the amount at stake of resolved cases, not money won; `money` splits it (D-060)
            "money_resolved": money, "resolved_by": by, "money_resolved_by": money_by,
            "money": money_tiers.ledger(cases), "by_state": by_state(cases),
            "dropped": sum(1 for c in cases if c.stage == "closed" and c.resolution in NOT_REAL),
            "open": sum(1 for c in cases if c.stage != "closed")}


def snapshot(customer_id: str, day: str | None = None) -> dict:
    """Write today's funnel (once per day; a second call the same day replaces it) and score it in Langfuse."""
    from app.runtime import tracing
    day = day or date.today().isoformat()
    data = funnel(customer_id)
    with session() as s:
        row = s.scalars(select(OutcomeSnapshot).where(OutcomeSnapshot.customer_id == customer_id,
                                                      OutcomeSnapshot.day == day)).first()
        if row is None:
            s.add(OutcomeSnapshot(customer_id=customer_id, day=day, data=data))
        else:
            row.data = data
    try:
        with tracing._observe(name="outcomes", as_type="span", input={"customer_id": customer_id, "day": day},
                              output=data, trace_attributes={"tags": ["outcomes", f"customer:{customer_id}"]}) as obs:
            tid = getattr(obs, "trace_id", None)
        n = max(data["cases"], 1)
        for k in STEPS[1:]:
            tracing.score(tid, f"outcome_share_{k}", round(data["reached"][k] / n, 3), f"{data['reached'][k]} of {n} cases",
                          metadata={"evaluator": "outcome_funnel", "evaluator_version": FUNNEL_VERSION,
                                    "customer_id": customer_id, "day": day, "cases": data["cases"]})
        for who, count in data["resolved_by"].items():
            tracing.score(tid, f"outcome_resolved_by_{who}", round(count / n, 3), f"{count} of {n} cases",
                          metadata={"evaluator": "outcome_funnel", "evaluator_version": FUNNEL_VERSION,
                                    "customer_id": customer_id, "day": day, "cases": data["cases"]})
        tracing.flush()
    except Exception as e:  # noqa: BLE001  the snapshot in the database is what counts
        logging.getLogger(__name__).warning("outcome snapshot not sent to Langfuse: %s", e)
    return data


def history(customer_id: str) -> list[dict]:
    with session() as s:
        return [{"day": r.day, **r.data} for r in s.scalars(select(OutcomeSnapshot).where(
            OutcomeSnapshot.customer_id == customer_id).order_by(OutcomeSnapshot.day))]
