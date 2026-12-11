"""The story of one case, from discovery to outcome, as ordered steps.

Built from what the company already records (events, turns with their tool calls,
internal messages, mail threads and drafts, objectives); nothing extra has to be logged.
Each step says who did what, where, with whom, and links to its evidence and trace.

Step kinds:
  evidence   an agent read documents or queried tables in the turn that led to the case
  discovered the case was opened
  update     the claim, status, value or evidence changed (consecutive edits by one agent merge)
  handoff    an agent gave work on the case to a colleague (task message)
  message    any other internal message about the case
  draft      an email was drafted;  review: a manager or the founder decided it
  email_out  an email went out;     email_in: a reply came in
  approval   a decision was asked of or given by a human
  objective  the case serves this objective
  status     the case was resolved or dropped
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, Approval, Case, Event, Message

CASE_REF = re.compile(r"\bcases?\s*#?\s*(\d+(?:\s*(?:,|/|and|&)\s*#?\s*\d+)*)", re.I)
READ_TOOLS = ("read_document", "extract_fields", "load_table")
QUERY_TOOLS = ("sql", "describe_tables")
MERGE_WINDOW = timedelta(minutes=3)


def _mentions(text: str, case_id: int) -> bool:
    for m in CASE_REF.finditer(text or ""):
        if case_id in {int(n) for n in re.findall(r"\d+", m.group(1))}:
            return True
    return False


def _iso(ts: datetime | None) -> str | None:
    return ts.isoformat() if ts else None


def _place_of_path(customer, path: str) -> str | None:
    try:
        from app.workspace import places
    except ImportError:
        return None
    if customer is None or not path:
        return None
    party = places.party_of(customer, path)
    return places.place_id(party.kind, party.key) if party else f"customer:{customer.id}"


def _touches(call: dict, case_id: int) -> bool:
    inp = call.get("input") or {}
    if inp.get("case_id") == case_id:
        return True
    if call["name"] == "open_case" and f"#{case_id}" in str(call.get("result", ""))[:80]:
        return True
    return _mentions(str(inp.get("body", "")), case_id)


def build(case_id: int) -> dict | None:
    from app.runtime.models import Objective, Turn

    with session() as s:
        case = s.get(Case, case_id)
        if case is None:
            return None
        from app.core.models import Customer
        customer = s.get(Customer, case.customer_id)
        names = {a.id: a.name for a in s.scalars(select(Agent))}
        names |= {"human": "Founder", "system": "System"}
        case_events = [e for e in s.scalars(select(Event).where(Event.type.in_(("case.opened", "case.updated")))
                                            .order_by(Event.id))
                       if (e.payload or {}).get("case_id") == case_id]
        msgs = [m for m in s.scalars(select(Message).order_by(Message.id))
                if (m.meta or {}).get("case_id") == case_id or _mentions(m.body, case_id)]
        approvals = list(s.scalars(select(Approval).where(Approval.case_id == case_id)))
        objectives = [o for o in s.scalars(select(Objective)) if case_id in (o.case_ids or [])]
        turns = list(s.scalars(select(Turn).where(Turn.dry_run.is_(False)).order_by(Turn.id)))
        mail_threads, mail_msgs, drafts = [], [], []
        try:
            from app.mail.models import MailDraft, MailMessage, MailThread
            mail_threads = list(s.scalars(select(MailThread).where(MailThread.case_id == case_id)))
            tids = [t.id for t in mail_threads]
            if tids:
                mail_msgs = list(s.scalars(select(MailMessage).where(MailMessage.thread_id.in_(tids),
                                                                      MailMessage.dry_run.is_(False))))
            drafts = list(s.scalars(select(MailDraft).where(MailDraft.case_id == case_id)))
        except ImportError:
            pass
        s.expunge_all()

    def turn_at(agent_id: str | None, ts: datetime | None):
        if not agent_id or ts is None:
            return None
        for t in reversed(turns):
            if t.agent_id == agent_id and t.started_at <= ts and (t.finished_at is None or ts <= t.finished_at
                                                                  + timedelta(seconds=5)):
                return t
        return None

    def refs_for(agent_id, ts, **extra) -> dict:
        t = turn_at(agent_id, ts)
        r = {k: v for k, v in extra.items() if v is not None}
        if t:
            r |= {"turn_id": t.id, "trace_url": t.trace_url}
        return r

    steps: list[dict] = []

    def add(ts, kind, actor, title, *, target=None, place=None, detail="", **refs):
        steps.append({"ts": _iso(ts), "kind": kind, "actor": actor, "actor_name": names.get(actor, actor or ""),
                      "target": target, "target_name": names.get(target, target) if target else None,
                      "place": place, "title": title, "detail": detail[:1200],
                      "refs": refs_for(actor, ts, **refs)})

    # Discovery and the evidence gathered in the same turn, before the case was opened.
    opened = next((e for e in case_events if e.type == "case.opened"), None)
    if opened:
        t = turn_at(opened.agent_id, opened.ts)
        if t:
            reads, queries = [], 0
            for c in t.tool_call_log or []:
                if c["name"] == "open_case" and (case.title[:40] in str(c.get("input", {}).get("title", ""))):
                    break
                if c["name"] in READ_TOOLS:
                    reads.append(str(c.get("input", {}).get("path", "")))
                elif c["name"] in QUERY_TOOLS:
                    queries += 1
            reads = list(dict.fromkeys(p for p in reads if p))
            if reads or queries:
                places = [p for p in (_place_of_path(customer, r) for r in reads) if p]
                add(t.started_at, "evidence", opened.agent_id,
                    f"Read {len(reads)} source(s) and ran {queries} quer{'y' if queries == 1 else 'ies'}",
                    place=(max(set(places), key=places.count) if places else "archive"),
                    detail="\n".join(reads[:12]) + (f"\n… and {len(reads) - 12} more" if len(reads) > 12 else ""),
                    sources=reads[:30])
        p = opened.payload or {}
        value = f"{p.get('value_amount'):,.0f} {p.get('value_currency') or ''}".strip() if p.get("value_amount") else ""
        add(opened.ts, "discovered", opened.agent_id, f"Opened the case: {p.get('title', case.title)}",
            place=f"customer:{case.customer_id}", detail=value)

    # The work behind the case: every turn that touched it, with what it read, queried and checked.
    discovery_turn = turn_at(opened.agent_id, opened.ts) if opened else None
    for t in turns:
        if discovery_turn is not None and t.id == discovery_turn.id:
            continue
        log = t.tool_call_log or []
        if not any(_touches(c, case_id) for c in log):
            continue
        reads = list(dict.fromkeys(str(c.get("input", {}).get("path", "")) for c in log
                                   if c["name"] in READ_TOOLS and c.get("input", {}).get("path")))
        queries = sum(1 for c in log if c["name"] in QUERY_TOOLS)
        threads = sorted({c.get("input", {}).get("thread_id") for c in log
                          if c["name"] == "read_email_thread" and c.get("input", {}).get("thread_id")})
        bits = ([f"read {len(reads)} document(s)"] if reads else []) + (
            [f"ran {queries} quer{'y' if queries == 1 else 'ies'}"] if queries else []) + (
            [f"read mail thread {', '.join('#' + str(x) for x in threads)}"] if threads else [])
        if not bits:
            continue
        places = [p for p in (_place_of_path(customer, r) for r in reads) if p]
        add(t.started_at, "work", t.agent_id, f"{names.get(t.agent_id, t.agent_id)} " + ", ".join(bits),
            place=(max(set(places), key=places.count) if places else "archive"),
            detail=(t.summary or "") + ("\n\nSources:\n" + "\n".join(reads[:15]) if reads else ""),
            sources=reads[:30])

    # Updates, merged per agent within a short window; status changes always stand alone.
    last: dict | None = None
    last_ts: datetime | None = None
    for e in case_events:
        if e.type != "case.updated":
            continue
        p = e.payload or {}
        st = p.get("status")
        if st in ("resolved", "dropped"):
            add(e.ts, "status", e.agent_id, f"Case {st}", detail=p.get("summary", ""))
            last = None
            continue
        if last is not None and last["actor"] == e.agent_id and e.ts - last_ts <= MERGE_WINDOW:
            last["count"] += 1
            last["title"] = f"Updated the case ({last['count']} edits)"
            last["detail"] = (p.get("summary") or last["detail"])[:1200]
            last_ts = e.ts
            continue
        add(e.ts, "update", e.agent_id, "Updated the case" + (f" (status {st})" if st and st != "open" else ""),
            detail=p.get("summary", ""))
        last, last_ts = steps[-1], e.ts
        last["count"] = 1

    # Internal messages: hand-overs and discussion.
    for m in msgs:
        if m.from_id == "system" and m.kind in ("followup",):
            continue
        kind = "handoff" if m.kind == "task" and m.from_id not in ("system", "human") else "message"
        verb = "handed work to" if kind == "handoff" else "wrote to"
        first = re.split(r"(?<=[.!?])\s|\n", (m.body or "").strip(), maxsplit=1)[0][:110]
        who = names.get(m.from_id, m.from_id)
        if m.from_id == "system":
            title = f"To {names.get(m.to_id, m.to_id)}: {first}"
        else:
            title = f"{who} {verb} {names.get(m.to_id, m.to_id)}: {first}"
        add(m.created_at, kind, m.from_id, title, target=m.to_id, place="hq", detail=m.body, message_id=m.id)

    # Mail: drafts, reviews, what went out and what came back.
    thread_by_id = {t.id: t for t in mail_threads}
    for d in drafts:
        add(d.created_at, "draft", d.agent_id, f"Drafted an email to {d.to_name or d.to_address.split('@')[0]}",
            place="hq", detail=d.body or "", draft_id=d.id, thread_id=d.thread_id)
        if d.decided_at:
            by = d.decided_by or "human"
            add(d.decided_at, "review", by, f"{'Approved' if d.status == 'approved' else 'Rejected'} the draft"
                + (f" from {names.get(d.agent_id, d.agent_id)}" if d.agent_id else ""), target=d.agent_id,
                place="hq", detail=d.note or "", draft_id=d.id)
    for mm in sorted(mail_msgs, key=lambda x: x.at):
        t = thread_by_id.get(mm.thread_id)
        who = (t.counterpart_name if t else "") or (mm.to_address if mm.direction == "out" else mm.from_address)
        if mm.direction == "out":
            add(mm.at, "email_out", mm.agent_id or "human", f"Email sent to {who}", place=t.place_id if t else None,
                detail=mm.text, thread_id=mm.thread_id)
        else:
            add(mm.at, "email_in", None, f"{who} replied", place=t.place_id if t else None, detail=mm.text,
                thread_id=mm.thread_id)
            steps[-1]["actor_name"] = who

    for a in approvals:
        add(a.created_at, "approval", a.requested_by, f"Asked {a.approver or 'a person'} to decide",
            detail=a.question, approval_id=a.id)
        if a.decided_at:
            add(a.decided_at, "approval", "human", f"Decision: {a.status}", detail=a.answer or "", approval_id=a.id)

    for o in objectives:
        add(o.created_at, "objective", o.created_by, f"Serves objective #{o.id}: {o.title}",
            target=o.owner_agent_id, detail=o.progress or "", objective_id=o.id)

    steps.sort(key=lambda x: x["ts"] or "")
    people = sorted({x["actor"] for x in steps if x["actor"] in names and x["actor"] not in ("system",)})
    return {
        "case": {"id": case.id, "title": case.title, "type": case.type, "status": case.status,
                 "owner": case.owner_agent_id, "value_amount": case.value_amount,
                 "value_currency": case.value_currency, "summary": case.summary,
                 "created_at": _iso(case.created_at), "updated_at": _iso(case.updated_at)},
        "participants": people,
        "places": sorted({x["place"] for x in steps if x["place"]}),
        "steps": steps,
    }
