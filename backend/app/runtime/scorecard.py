"""The value scorecard (D-049, docs/value-scorecard.md): what the work is worth beyond money.

Seven measures in the vocabulary automotive buyers already use (Odette/AIAG LK03: problem notification,
responsiveness, production disruption). Code on the database, no judge, nothing customer-specific. A measure that
needs a figure only the customer has (their own buyer minutes, their line-stop rate) says so instead of guessing.
"""
from statistics import median

from sqlalchemy import func, select

from app.core.db import session
from app.core.models import Approval, Case
from app.runtime.cases import parse_when

DROPPED = ("invalid", "duplicate")


def _med(xs: list[float], nd: int = 1) -> float | None:
    return round(median(xs), nd) if xs else None


def _hours(a, b) -> float:
    return (b - a).total_seconds() / 3600


def outcome_class(c: Case) -> str:
    """How a closed case ended, by what proves it: the supplier's own evidence, our position enforced with notice,
    a decision, the decider choosing to do nothing, or dropped (the finding was wrong or a duplicate)."""
    if c.resolution in DROPPED:
        return "dropped"
    if c.resolution == "no_action":
        return "no_action"
    proof = c.closing_proof or {}
    kind = proof.get("kind")
    if kind in ("recovery", "notice_and_recovery"):  # D-060: the supplier's evidence that money came back
        return "supplier_evidence"
    if kind == "decision_and_notice" or proof.get("notice_email_id"):
        return "enforced"
    if kind == "evidence" or (kind == "either" and proof.get("evidence") and not proof.get("decision_id")):
        return "supplier_evidence"
    return "decided"


def report(customer_id: str | None = None, since: str | None = None) -> dict:
    from app.mail.models import MailMessage, MailThread
    from app.runtime.models import LLMCall as LlmCall
    t0 = parse_when(since) if since else None
    with session() as s:
        cq = select(Case)
        if customer_id:
            cq = cq.where(Case.customer_id == customer_id)
        if t0:
            cq = cq.where(Case.created_at >= t0)
        cs = list(s.scalars(cq))
        ids = {c.id for c in cs}
        aps = [a for a in s.scalars(select(Approval)) if a.case_id in ids]
        tq = select(MailThread)
        if customer_id:
            tq = tq.where(MailThread.customer_id == customer_id)
        threads = {t.id: t for t in s.scalars(tq)}
        mails = list(s.scalars(select(MailMessage).where(MailMessage.thread_id.in_(list(threads) or [-1]))
                               .order_by(MailMessage.at)))
        lq = select(func.coalesce(func.sum(LlmCall.cost_usd), 0.0))
        spend = float(s.scalar(lq.where(LlmCall.at >= t0) if t0 else lq) or 0.0)

    by_thread: dict[int, list] = {}
    for m in mails:
        by_thread.setdefault(m.thread_id, []).append(m)
    case_threads: dict[int, set[int]] = {}
    for t in threads.values():
        if t.case_id in ids:
            case_threads.setdefault(t.case_id, set()).add(t.id)
    for a in aps:
        if a.mail_thread_id:
            case_threads.setdefault(a.case_id, set()).add(a.mail_thread_id)

    real = [c for c in cs if c.resolution not in DROPPED]
    closed = [c for c in cs if c.stage == "closed"]
    real_closed = [c for c in closed if c.resolution not in DROPPED]

    # 1. Warning lead time: how long before the need date a problem was flagged
    lead = [_hours(c.created_at, c.deadline_at) / 24 for c in real if c.deadline_at and c.deadline_at > c.created_at]
    overdue = sum(1 for c in real if c.deadline_at and c.deadline_at <= c.created_at)

    # 2. Detection precision: of the detector cases that ended, how many were real
    det = [c for c in closed if (c.created_by or "").startswith("detector:")]
    per_detector: dict[str, dict[str, int]] = {}
    for c in det:
        d = per_detector.setdefault(c.created_by.split(":", 1)[1], {"real": 0, "invalid": 0, "duplicate": 0})
        d[c.resolution if c.resolution in DROPPED else "real"] += 1
    n_real = sum(d["real"] for d in per_detector.values())
    n_invalid = sum(d["invalid"] for d in per_detector.values())

    # 3. Time to resolution, and where the time goes
    to_close = [_hours(c.created_at, c.closed_at) for c in real_closed if c.closed_at]
    first_out = []
    for c in cs:
        outs = [m.at for tid in case_threads.get(c.id, ()) for m in by_thread.get(tid, ())
                if m.direction == "out" and m.at >= c.created_at]
        if outs:
            first_out.append(_hours(c.created_at, min(outs)) * 60)
    to_decision = [_hours(a.created_at, a.decided_at) * 60 for a in aps if a.status == "decided" and a.decided_at]

    # 4. Supplier responsiveness: each ask to a supplier, and the first real answer after it
    asks, answered, reply_min = 0, 0, []
    per_supplier: dict[str, list] = {}
    for tid, ms in by_thread.items():
        t = threads[tid]
        if t.kind != "supplier":
            continue
        who = t.counterpart_name or t.party_key or t.counterpart_address
        for i, m in enumerate(ms):
            if m.direction != "out":
                continue
            asks += 1
            ans = next((r for r in ms[i + 1:] if r.direction == "in" and not r.auto_reply), None)
            row = per_supplier.setdefault(who, [0, 0, []])
            row[0] += 1
            if ans:
                answered += 1
                row[1] += 1
                mins = _hours(m.at, ans.at) * 60
                reply_min.append(mins)
                row[2].append(mins)

    # 5. Outcome mix, by what proves it
    mix: dict[str, int] = {}
    for c in closed:
        k = outcome_class(c)
        mix[k] = mix.get(k, 0) + 1

    # 6. Buyer effort: the customer's people's own mails per case that ended, and model spend
    touches = []
    for c in real_closed:
        touches.append(sum(1 for tid in case_threads.get(c.id, ()) if threads.get(tid) and threads[tid].kind == "customer"
                           for m in by_thread.get(tid, ()) if m.direction == "in" and not m.auto_reply))

    return {
        "customer_id": customer_id, "since": t0.isoformat() if t0 else None,
        "cases": {"total": len(cs), "closed": len(closed), "ended_real": len(real_closed)},
        "measures": [
            {"key": "warning_lead_time", "label": "Warning lead time", "unit": "days",
             "value": _med(lead), "n": len(lead), "detail": {"already_overdue_when_found": overdue},
             "means": "How long before the need date a problem was flagged (median).",
             "baseline": None, "needs": "when the customer's buyers acted on similar past problems"},
            {"key": "detection_precision", "label": "Detection precision", "unit": "share",
             "value": round(n_real / (n_real + n_invalid), 2) if n_real + n_invalid else None, "n": len(det),
             "detail": {"per_detector": per_detector},
             "means": "Of detector findings that ended, the share that were real problems (duplicates are counted "
                      "apart: they were real, but already on another case).",
             "baseline": None, "needs": "a sample graded by the customer's buyers"},
            {"key": "time_to_resolution", "label": "Time to resolution", "unit": "hours",
             "value": _med(to_close), "n": len(to_close),
             "detail": {"p90_hours": round(sorted(to_close)[int(0.9 * (len(to_close) - 1))], 1) if to_close else None,
                        "minutes_to_first_mail": _med(first_out), "minutes_to_decision": _med(to_decision)},
             "means": "From case opened to an outcome (median), and where the time goes.",
             "baseline": None, "needs": "the customer's own time from problem to resolution"},
            {"key": "supplier_responsiveness", "label": "Supplier responsiveness", "unit": "share",
             "value": round(answered / asks, 2) if asks else None, "n": asks,
             "detail": {"median_reply_minutes": _med(reply_min),
                        "per_supplier": sorted(({"supplier": k, "asks": v[0], "answered": v[1],
                                                 "median_reply_minutes": _med(v[2])}
                                                for k, v in per_supplier.items()), key=lambda r: -r["asks"])},
             "means": "Share of our asks to suppliers that got a real answer, and how fast.",
             "baseline": None, "needs": "the same measure while people chased, if the mail history exists"},
            {"key": "outcome_mix", "label": "Outcomes with proof", "unit": "count",
             "value": mix.get("supplier_evidence", 0) + mix.get("enforced", 0) + mix.get("decided", 0)
             + mix.get("no_action", 0), "n": len(closed), "detail": mix,
             "means": "How cases ended, by what proves it: the supplier's own evidence, our position enforced "
                      "with a notice, the decider's choice, or the decider choosing to do nothing.",
             "baseline": None, "needs": None},
            {"key": "buyer_effort", "label": "Buyer effort per case", "unit": "mails",
             "value": round(sum(touches) / len(touches), 1) if touches else None, "n": len(touches),
             "detail": {"model_spend_usd": round(spend, 2),
                        "usd_per_case": round(spend / len(cs), 2) if cs else None,
                        "usd_per_outcome": round(spend / len(real_closed), 2) if real_closed else None,
                        "spend_scope": "all model calls of the company in the period"},
             "means": "Mails the customer's people wrote per case that reached an outcome; the rest was done "
                      "for them. Model spend per case beside it.",
             "baseline": None, "needs": "minutes a buyer spends on one supplier problem today"},
            {"key": "disruption_avoided", "label": "Disruption avoided", "unit": "money",
             "value": None, "n": 0, "detail": {},
             "means": "Risk-adjusted: chance of a line stop without us x hours at risk x cost per hour, kept apart "
                      "from savings.",
             "baseline": None, "needs": "the customer's line-stop cost or chargeback rate"},
        ],
    }
