"""What waits for a person on the customer's side, case by case (D-054).

Three kinds, each with enough context that the person knows what they approve without opening anything else:
  draft     a mail that passed every check and waits to be sent, edited or stopped
  decision  a decision request with its options, recommendation and evidence
  stuck     a case whose owner has woken several times without progress; a line from the person can unblock it
"""
from __future__ import annotations

from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, Approval, Case
from app.runtime import cases

KIND_ORDER = {"decision": 0, "draft": 1, "stuck": 2}


def _agent(agents: dict[str, Agent], aid: str | None) -> dict:
    a = agents.get(aid or "")
    return {"id": aid, "name": a.name if a else (aid or ""), "title": a.title if a else ""}


def _why(trace_id: str | None, agent_id: str, case_id: int | None) -> str:
    """The writing turn's own summary: why the agent wrote this."""
    from app.runtime.models import Turn
    with session() as s:
        t = None
        if trace_id:
            t = s.scalars(select(Turn).where(Turn.trace_id == trace_id)).first()
        if t is None and case_id:
            t = s.scalars(select(Turn).where(Turn.agent_id == agent_id, Turn.case_id == case_id)
                          .order_by(Turn.id.desc())).first()
        return (t.summary or "")[:1200] if t is not None else ""


def _checks(d) -> list[dict]:
    """The checks the mail passed: the hard rules and the checker's checklist."""
    from app.runtime.models import MailCheck
    with session() as s:
        c = s.get(MailCheck, d.check_id) if d.check_id else None
    if c is None:
        return []
    out = [{"name": "hard rules", "ok": True, "note": f"intent {c.intent}, tier {c.tier}"}]
    for k, v in (c.checks or {}).items():
        out.append({"name": k.replace("_", " "), "ok": bool(v), "note": ""})
    if c.stage == "checker":
        out.append({"name": "checker verdict", "ok": c.verdict == "pass", "note": c.checker_version})
    return out


def _record(**where) -> dict:
    """How a person decided earlier held mail of this agent, or to this recipient (D-055)."""
    from app.mail.models import MailDraft
    from app.runtime.feedback import outcome_of
    out = {"approved": 0, "edited": 0, "rejected": 0}
    with session() as s:
        q = select(MailDraft).where(MailDraft.status.in_(("approved", "rejected")))
        for k, v in where.items():
            q = q.where(getattr(MailDraft, k) == v)
        for d in s.scalars(q):
            out[outcome_of(d)] += 1
    out["reviewed"] = sum(out.values())
    return out


def trust_options(d, agents: dict[str, Agent], case: Case | None) -> list[dict]:
    """The scopes a person can stop being asked for, from this mail (D-055)."""
    author = agents.get(d.agent_id)
    opts = []
    if d.case_id:
        opts.append({"scope": "case", "key": str(d.case_id), "label": f"this case (#{d.case_id})"})
    if d.party_kind == "supplier" and d.party_key:
        opts.append({"scope": "supplier", "key": d.party_key.lower(), "label": f"supplier {d.party_key}"})
    opts.append({"scope": "person", "key": d.to_address.lower(), "label": d.to_name or d.to_address,
                 "record": _record(to_address=d.to_address)})
    opts.append({"scope": "agent", "key": d.agent_id, "label": author.name if author else d.agent_id,
                 "record": _record(agent_id=d.agent_id)})
    if d.customer_id:
        opts.append({"scope": "customer", "key": d.customer_id, "label": "everything for this customer"})
    return opts


def draft_item(d, agents: dict[str, Agent], case: Case | None) -> dict:
    from app.mail import service
    return {"customer_id": d.customer_id, "trust": trust_options(d, agents, case),"kind": "draft", "key": f"draft:{d.id}", "id": d.id, "case_id": d.case_id,
            "case_title": case.title if case else "", "created_at": d.created_at.isoformat(), "due_at": None,
            "author": _agent(agents, d.agent_id), "to_name": d.to_name, "to": d.to_address, "to_kind": d.party_kind,
            "intent": d.intent, "op": d.op, "subject": d.subject, "body": d.body, "text": service.text_for(d),
            "thread_id": d.thread_id, "checks": _checks(d), "why": _why(d.trace_id, d.agent_id, d.case_id)}


def decision_trust(a: Approval, agents: dict[str, Agent], case: Case | None) -> list[dict]:
    """The scopes a person can stop being asked for, from this decision (D-057)."""
    from app.overseer.staffing import supplier_of
    author = agents.get(a.requested_by)
    opts = []
    if a.case_id:
        opts.append({"scope": "case", "key": str(a.case_id), "label": f"this case (#{a.case_id})"})
    sup = supplier_of(case) if case is not None else None
    if sup:
        opts.append({"scope": "supplier", "key": sup.lower(), "label": f"supplier {sup}"})
    opts.append({"scope": "agent", "key": a.requested_by, "label": author.name if author else a.requested_by})
    if a.customer_id:
        opts.append({"scope": "customer", "key": a.customer_id, "label": "everything for this customer"})
    return opts


def decision_item(a: Approval, agents: dict[str, Agent], case: Case | None) -> dict:
    return {"customer_id": a.customer_id, "trust": decision_trust(a, agents, case), "kind": "decision", "key": f"decision:{a.id}", "id": a.id, "case_id": a.case_id,
            "case_title": case.title if case else "", "created_at": a.created_at.isoformat(),
            "due_at": a.due_at.isoformat() if a.due_at else None, "author": _agent(agents, a.requested_by),
            "channel": a.channel, "decider": a.decider_name or a.approver, "basis": a.basis, "topic": a.topic,
            "options": a.options or [], "recommended": a.recommended, "why_now": a.why_now,
            "after_reply": a.after_reply, "evidence": a.evidence or [], "thread_id": a.mail_thread_id,
            "queued": a.queued_at is not None}


def stuck_item(c: Case, agents: dict[str, Agent]) -> dict:
    return {"kind": "stuck", "key": f"stuck:{c.id}", "id": c.id, "case_id": c.id, "case_title": c.title,
            "created_at": (c.updated_at or c.created_at).isoformat(), "due_at": None,
            "author": _agent(agents, c.owner_agent_id), "wakes": c.idle_wakes, "next_action": c.next_action,
            "summary": c.summary}


def needs_you(customer_id: str | None = None, case_id: int | None = None) -> list[dict]:
    from app.mail.models import MailDraft
    with session() as s:
        agents = {a.id: a for a in s.scalars(select(Agent))}
        dq = select(MailDraft).where(MailDraft.status == "pending")
        aq = select(Approval).where(Approval.status == "pending")
        cq = select(Case).where(Case.stage != "closed", Case.idle_wakes >= cases.STALL_AFTER)
        if customer_id:
            dq, aq, cq = (dq.where(MailDraft.customer_id == customer_id), aq.where(Approval.customer_id == customer_id),
                          cq.where(Case.customer_id == customer_id))
        if case_id is not None:
            dq, aq, cq = dq.where(MailDraft.case_id == case_id), aq.where(Approval.case_id == case_id), \
                cq.where(Case.id == case_id)
        drafts, approvals, stuck = list(s.scalars(dq)), list(s.scalars(aq)), list(s.scalars(cq))
        ids = {x.case_id for x in drafts + approvals if x.case_id}
        by_id = {c.id: c for c in s.scalars(select(Case).where(Case.id.in_(ids or [-1])))}
        s.expunge_all()
    items = [draft_item(d, agents, by_id.get(d.case_id)) for d in drafts]
    items += [decision_item(a, agents, by_id.get(a.case_id)) for a in approvals]
    busy = {i["case_id"] for i in items}
    items += [stuck_item(c, agents) for c in stuck if c.id not in busy]  # a case waiting on the person is not stuck
    items.sort(key=lambda i: (KIND_ORDER[i["kind"]], i["due_at"] or "9999", i["created_at"]))
    return items


def summary(customer_id: str | None = None) -> dict:
    items = needs_you(customer_id)
    per_case: dict[int, dict] = {}
    for i in items:
        if i["case_id"] is None:
            continue
        e = per_case.setdefault(i["case_id"], {"case_id": i["case_id"], "title": i["case_title"], "draft": 0,
                                               "decision": 0, "stuck": 0})
        e[i["kind"]] += 1
    return {"total": len(items), "items": items, "cases": list(per_case.values())}


def hint(case_id: int, text: str, by: str = "human") -> int:
    """A person gives a stuck case's owner a line; the owner wakes on it."""
    from app.core import events
    from app.runtime import messaging
    with session() as s:
        c = s.get(Case, case_id)
        if c is None or c.stage == "closed" or not c.owner_agent_id:
            raise ValueError("no open case with an owner")
        owner, customer_id = c.owner_agent_id, c.customer_id
        c.idle_wakes = 0
    mid = messaging.send_message(by, owner, f"About case #{case_id}, from a person on the customer's side: {text.strip()}",
                                 kind="task", meta={"case_id": case_id})
    events.emit("case.hinted", agent_id=owner, customer_id=customer_id, case_id=case_id, text=text.strip()[:300])
    return mid
