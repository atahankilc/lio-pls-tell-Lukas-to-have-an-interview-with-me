"""Outcome numbers (foundations §6.1 layer 3, leading indicators). Code on the database, no judge."""
from statistics import median

from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, Approval, Case, Message
from app.runtime import money
from app.runtime.cases import STALL_AFTER, parse_when
from app.runtime.models import MailCheck, Turn


def _by_currency(cases) -> dict[str, float]:
    out: dict[str, float] = {}
    for c in cases:
        if c.value_amount:
            cur = c.value_currency or "?"
            out[cur] = round(out.get(cur, 0.0) + float(c.value_amount), 2)
    return out

def _savings(cases) -> dict[str, float]:
    """Negotiation savings a year of closed price cases, per currency (D-043)."""
    out: dict[str, float] = {}
    for c in cases:
        sv = (c.closing_proof or {}).get("saving") if c.stage == "closed" else None
        if sv and sv.get("amount") is not None:
            cur = sv.get("currency") or "?"
            out[cur] = round(out.get(cur, 0.0) + float(sv["amount"]), 2)
    return out


def _minutes(a, b) -> float:
    return round((b - a).total_seconds() / 60, 1)


def report(customer_id: str | None = None, since: str | None = None) -> dict:
    from app.mail.models import MailMessage, MailThread
    t0 = parse_when(since) if since else None
    with session() as s:
        cq = select(Case)
        if customer_id:
            cq = cq.where(Case.customer_id == customer_id)
        if t0:
            cq = cq.where(Case.created_at >= t0)
        cs = list(s.scalars(cq))
        case_ids = {c.id for c in cs}
        aps = [a for a in s.scalars(select(Approval)) if a.case_id in case_ids]
        if t0:
            aps = [a for a in aps if a.created_at >= t0]
        tq = select(MailThread)
        if customer_id:
            tq = tq.where(MailThread.customer_id == customer_id)
        threads = {t.id: t for t in s.scalars(tq)}
        mq = select(MailMessage).where(MailMessage.thread_id.in_(list(threads) or [-1]))
        if t0:
            mq = mq.where(MailMessage.at >= t0)
        mails = list(s.scalars(mq.order_by(MailMessage.at)))
        kq = select(MailCheck)
        if customer_id:
            kq = kq.where(MailCheck.customer_id == customer_id)
        checks = list(s.scalars(kq.where(MailCheck.created_at >= t0) if t0 else kq))
        agents = set(s.scalars(select(Agent.id)))
        msgq = select(Message).where(Message.from_id.in_(agents), Message.to_id.in_(agents))
        internal = len(list(s.scalars(msgq.where(Message.created_at >= t0) if t0 else msgq)))
        turnq = select(Turn).where(Turn.dry_run.is_(False))
        turns = list(s.scalars(turnq.where(Turn.started_at >= t0) if t0 else turnq))

    thread_case = {tid: t.case_id for tid, t in threads.items() if t.case_id}
    thread_case.update({a.mail_thread_id: a.case_id for a in aps if a.mail_thread_id})
    out_mails = [m for m in mails if m.direction == "out"]
    in_mails = [m for m in mails if m.direction == "in"]

    first_out: dict[int, object] = {}
    for m in out_mails:
        cid = thread_case.get(m.thread_id)
        if cid and cid not in first_out:
            first_out[cid] = m.at
    to_first = [_minutes(c.created_at, first_out[c.id]) for c in cs if c.id in first_out and first_out[c.id] >= c.created_at]

    by_stage: dict[str, int] = {}
    by_resolution: dict[str, int] = {}
    for c in cs:
        by_stage[c.stage] = by_stage.get(c.stage, 0) + 1
        if c.resolution:
            by_resolution[c.resolution] = by_resolution.get(c.resolution, 0) + 1

    def answered(a: Approval) -> bool:
        return any(m.thread_id == a.mail_thread_id and m.at >= a.created_at and not m.auto_reply for m in in_mails)
    sent = [a for a in aps if a.mail_thread_id]
    decided = [a for a in aps if a.status == "decided"]
    to_decision = [_minutes(a.created_at, a.decided_at) for a in decided if a.decided_at]

    def kind(m) -> str:
        return threads[m.thread_id].kind if m.thread_id in threads else "unknown"
    sup_out = [m for m in out_mails if kind(m) == "supplier"]
    sup_threads_out = {m.thread_id for m in sup_out}
    sup_answered = {m.thread_id for m in in_mails if m.thread_id in sup_threads_out and not m.auto_reply}
    cust_out = [m for m in out_mails if kind(m) == "customer"]
    intents: dict[str, int] = {}
    for c in checks:
        if c.verdict == "pass" and (c.stage == "checker" or c.tier == 0):
            intents[c.intent] = intents.get(c.intent, 0) + 1

    return {
        "since": t0.isoformat() if t0 else None,
        "cases": {
            "total": len(cs), "by_stage": by_stage, "closed": by_stage.get("closed", 0), "by_resolution": by_resolution,
            "with_external_mail": len(first_out), "minutes_to_first_external_mail_median":
                median(to_first) if to_first else None,
            "stalled": sum(1 for c in cs if c.idle_wakes >= STALL_AFTER and c.stage != "closed"),
            # per currency: amounts in different currencies are never added (they were before)
            "money_at_stake_open": _by_currency(c for c in cs if c.stage != "closed"),
            # D-060: at risk (open, no claim yet), claimed (open, our notice went out), recovered (the supplier's
            # evidence shows it came back). The amount of a case that closed any other way is not money won.
            "money": money.ledger(cs),
            "negotiation_saving_per_year": _savings(cs),
        },
        "decision_requests": {
            "created": len(aps), "sent": len(sent), "answered": sum(1 for a in sent if answered(a)),
            "decided": len(decided), "redirected": sum(1 for a in aps if a.status == "redirected"),
            "pending": sum(1 for a in aps if a.status == "pending"),
            "minutes_to_decision_median": median(to_decision) if to_decision else None,
        },
        "mail": {
            "out": len(out_mails), "in": len(in_mails), "to_suppliers": len(sup_out),
            "supplier_threads_answered": f"{len(sup_answered)}/{len(sup_threads_out)}", "to_customer_staff": len(cust_out),
            "cleared_by_intent": intents,
            "refused_hard": sum(1 for c in checks if c.verdict == "fail" and c.stage == "hard"),
            "refused_by_checker": sum(1 for c in checks if c.verdict == "fail" and c.stage == "checker"),
        },
        "internal_messages": internal,
        "internal_per_external_mail": round(internal / len(out_mails), 2) if out_mails else None,
        "turns": len(turns), "spend_usd": round(sum(t.cost_usd or 0 for t in turns), 4),
    }
