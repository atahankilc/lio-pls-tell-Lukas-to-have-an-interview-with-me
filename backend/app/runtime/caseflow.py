"""One case as a flow: who found it, who worked on it and why, who checked what, who was asked,
what they answered, and where it ended (or what it waits for).

Read-only, built from what the company already records: the case row, its events, the turns that
touched it (their summaries are the "why"), internal messages, detector findings, worker runs, the
documents its evidence rests on, the mail desk's checks, drafts, mail threads and decision requests.

Every node sits in one lane, the lane of whoever acted:
  data      the Document Controller (intake), detectors, workers
  team      our agents and the founder
  checks    the mail desk (hard rules), the checker judge, draft reviews
  customer  people at the customer
  supplier  people at suppliers (and anyone else outside)
A node that reaches another lane names it in `to_lane` (a mail out, a reply, a decision request).

Node kinds: indexed, detected, redetected, opened, assigned, work, worker, note, check, review,
mail_out, mail_in, ask, decision, closed.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, Approval, Case, Event, Message
from app.runtime.timeline import QUERY_TOOLS, READ_TOOLS, _mentions, _touches

CHECK_WINDOW = timedelta(minutes=10)  # a passed check belongs to a mail sent within this time
ASK_MAIL_WINDOW = timedelta(hours=6)  # a decision request's mail goes out within this time (D-038 batches)


def _iso(ts: datetime | None) -> str | None:
    return ts.isoformat() if ts else None


def _short(text: str | None, n: int = 240) -> str:
    t = re.sub(r"\s+", " ", (text or "")).strip()
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def _human(key: str) -> str:
    return (key or "").replace("_", " ").strip()


def _money(amount, currency) -> str:
    if amount is None:
        return ""
    return f"{amount:,.0f} {currency or ''}".strip()


def build(case_id: int) -> dict | None:
    from app.runtime.models import MailCheck, Objective, Turn

    with session() as s:
        case = s.get(Case, case_id)
        if case is None:
            return None
        agents = {a.id: a for a in s.scalars(select(Agent))}
        events = [e for e in s.scalars(select(Event).where(Event.type.in_(("case.opened", "case.updated", "case.closed")))
                                       .order_by(Event.id)) if (e.payload or {}).get("case_id") == case_id]
        msgs = [m for m in s.scalars(select(Message).order_by(Message.id))
                if (m.meta or {}).get("case_id") == case_id or _mentions(m.body, case_id)]
        approvals = list(s.scalars(select(Approval).where(Approval.case_id == case_id).order_by(Approval.id)))
        objectives = [o for o in s.scalars(select(Objective)) if case_id in (o.case_ids or [])]
        turns = list(s.scalars(select(Turn).where(Turn.dry_run.is_(False)).order_by(Turn.id)))
        checks = list(s.scalars(select(MailCheck).where(MailCheck.case_id == case_id).order_by(MailCheck.id)))
        findings, workers, docs = [], [], []
        try:
            from app.detect.models import DetectorFinding, WorkerRun
            findings = list(s.scalars(select(DetectorFinding).where(DetectorFinding.case_id == case_id)
                                      .order_by(DetectorFinding.id)))
            workers = list(s.scalars(select(WorkerRun).where(WorkerRun.case_id == case_id).order_by(WorkerRun.id)))
        except ImportError:
            pass
        paths = [str(e.get("source", "")) for e in (case.evidence or []) if isinstance(e, dict)]
        paths = list(dict.fromkeys(p for p in paths if p and ":" not in p.split("/")[0]))
        if paths:
            try:
                from app.knowledge.models import Document
                docs = list(s.scalars(select(Document).where(Document.customer_id == case.customer_id,
                                                             Document.path.in_(paths)).order_by(Document.indexed_at)))
            except ImportError:
                pass
        threads, mail, drafts = [], [], []
        try:
            from app.mail.models import MailDraft, MailMessage, MailThread
            threads = list(s.scalars(select(MailThread).where(MailThread.case_id == case_id)))
            tids = {t.id for t in threads} | {a.mail_thread_id for a in approvals if a.mail_thread_id}
            if tids:
                mail = list(s.scalars(select(MailMessage).where(MailMessage.thread_id.in_(tids),
                                                                MailMessage.dry_run.is_(False))
                                      .order_by(MailMessage.at)))
                known = {t.id for t in threads}
                threads += list(s.scalars(select(MailThread).where(MailThread.id.in_(tids - known))))
            drafts = list(s.scalars(select(MailDraft).where(MailDraft.case_id == case_id).order_by(MailDraft.id)))
        except ImportError:
            pass
        s.expunge_all()

    thread = {t.id: t for t in threads}
    try:
        from app.knowledge.ingest import clerk
        clerk_info = clerk()
    except ImportError:
        clerk_info = {"name": "Intake", "title": "Document Controller"}

    def name(actor: str | None) -> str:
        if not actor:
            return ""
        if actor in agents:
            return agents[actor].name
        if actor == "human":
            return "Founder"
        if actor == "intake":
            return clerk_info["name"]
        if actor.startswith("detector:"):
            return f"Detector: {_human(actor.split(':', 1)[1])}"
        return {"system": "System", "mail-desk": "Mail desk", "checker": "Checker judge", "worker": "Worker",
                "overseer": "Overseer", "detector": "Detector"}.get(actor, actor)

    def lane_of_thread(tid) -> str:
        t = thread.get(tid)
        return "customer" if t is not None and t.kind == "customer" else "supplier"

    def who_of_thread(tid) -> str:
        t = thread.get(tid)
        return (t.counterpart_name or t.party_key or "someone") if t is not None else "someone"

    def turn_at(agent_id: str | None, ts: datetime | None):
        if not agent_id or ts is None:
            return None
        for t in reversed(turns):
            if t.agent_id == agent_id and t.started_at <= ts and (t.finished_at is None
                                                                  or ts <= t.finished_at + timedelta(seconds=5)):
                return t
        return None

    nodes: list[dict] = []

    def add(ts, kind, lane, actor, title, *, to_lane=None, to_name=None, to_actor=None, text="", body="",
            items=None, chips=None, **refs) -> dict:
        n = {"id": f"n{len(nodes)}", "ts": _iso(ts), "kind": kind, "lane": lane, "actor": actor,
             "actor_name": name(actor), "to_lane": to_lane, "to_name": to_name, "to_actor": to_actor, "title": title,
             "text": text, "body": body[:6000], "items": items or [], "chips": chips or [],
             "refs": {k: v for k, v in refs.items() if v is not None}}
        nodes.append(n)
        return n

    # 1. The files the evidence rests on, as the Document Controller read them.
    if docs:
        first = {}
        for d in docs:
            first.setdefault(d.path, d)
        before = [d.indexed_at for d in first.values() if d.indexed_at <= case.created_at]
        when = max(before) if before else min(d.indexed_at for d in first.values())
        add(when, "indexed", "data", "intake",
            f"{clerk_info['name']} ({clerk_info['title']}) read {len(first)} of the files the evidence quotes",
            text=", ".join(sorted({_human(d.doc_type) or d.kind for d in first.values()})),
            items=[{"ts": _iso(d.indexed_at), "title": d.path.split("/")[-1], "text": _human(d.doc_type),
                    "sub": d.path} for d in first.values()])

    # 2. Discovery: a detector's finding, or an agent's own reading.
    opened = next((e for e in events if e.type == "case.opened"), None)
    by = (opened.payload or {}).get("by") if opened else None
    by = by or case.created_by
    prev_amount = None
    for f in findings:
        actor = f"detector:{f.detector}"
        data = {k: v for k, v in (f.data or {}).items() if isinstance(v, (str, int, float)) and len(str(v)) < 80}
        items = [{"title": _human(k), "text": str(v)} for k, v in list(data.items())[:10]]
        if f.outcome == "opened" or (f is findings[0] and f.outcome != "unchanged"):
            at = min(f.at, opened.ts) if opened else f.at  # the finding comes before the case it opens
            add(at, "detected", "data", actor, f"Found: {f.title}", to_lane="team", to_name=name(case.owner_agent_id),
                to_actor=(opened.agent_id if opened and opened.agent_id in agents else case.owner_agent_id),
                text=_money(f.amount, f.currency), items=items)
        elif f.outcome == "updated" and f.amount != prev_amount:
            add(f.at, "redetected", "data", actor, "Looked again after new data: the finding changed",
                text=f"{f.title} · {_money(f.amount, f.currency)}".strip(" ·"), items=items)
        prev_amount = f.amount

    # Turns that touched the case, with the case edits made inside them.
    edits_in_turn: dict[int, list[Event]] = {}
    loose_edits: list[Event] = []
    for e in events:
        if e.type != "case.updated":
            continue
        t = turn_at(e.agent_id, e.ts)
        (edits_in_turn.setdefault(t.id, []) if t else loose_edits).append(e)

    if opened:
        p = opened.payload or {}
        t = turn_at(opened.agent_id, opened.ts)
        if by and str(by).startswith("detector:"):
            title = "Opened the case from the detector's finding"
            actor, lane = opened.agent_id or by, "team" if opened.agent_id in agents else "data"
        else:
            title = "Spotted the problem and opened the case"
            actor, lane = opened.agent_id or by, "team"
        add(opened.ts, "opened", lane, actor, title, text=p.get("title", case.title),
            chips=[{"label": _money(p.get("value_amount"), p.get("value_currency")), "tone": "info"}]
            if p.get("value_amount") else [], trace_url=t.trace_url if t else None)

    for t in turns:
        log = t.tool_call_log or []
        if t.case_id != case_id and not any(_touches(c, case_id) for c in log) and t.id not in edits_in_turn:
            continue
        reads = list(dict.fromkeys(str(c.get("input", {}).get("path", "")) for c in log
                                   if c.get("name") in READ_TOOLS and c.get("input", {}).get("path")))
        queries = sum(1 for c in log if c.get("name") in QUERY_TOOLS)
        threads_read = sorted({c.get("input", {}).get("thread_id") for c in log
                               if c.get("name") == "read_email_thread" and c.get("input", {}).get("thread_id")})
        edits = edits_in_turn.get(t.id, [])
        statuses = [(e.payload or {}).get("status") for e in edits if (e.payload or {}).get("status")]
        concluded = next((str((e.payload or {}).get("summary")) for e in reversed(edits)
                          if (e.payload or {}).get("summary")), "")
        bits = ([f"{len(reads)} document{'s' if len(reads) != 1 else ''}"] if reads else []) + (
            [f"{queries} quer{'y' if queries == 1 else 'ies'}"] if queries else []) + (
            [f"{len(threads_read)} mail thread{'s' if len(threads_read) != 1 else ''}"] if threads_read else [])
        add(t.started_at, "work", "team", t.agent_id, "Worked on the case",
            text=_short(t.summary, 280),
            items=[{"ts": _iso(t.started_at), "title": "Read " + ", ".join(bits) if bits else "Turn",
                    "text": t.summary or "", "concluded": concluded, "status": statuses[-1] if statuses else "",
                    "sources": reads[:30], "url": t.trace_url}],
            chips=[{"label": f"status → {_human(statuses[-1])}", "tone": "info"}] if statuses else [],
            trace_url=t.trace_url)

    # Edits outside any turn: reassignments by the overseer, status set by the system.
    last_owner = (opened.payload or {}).get("owner") if opened else None
    for e in events:
        p = e.payload or {}
        if e.type == "case.updated" and p.get("owner") and p["owner"] != last_owner:
            add(e.ts, "assigned", "team", p.get("by") or e.agent_id or "system",
                f"Gave the case to {name(p['owner'])}", to_lane="team", to_name=name(p["owner"]), to_actor=p["owner"],
                text=f"Before: {name(last_owner)}" if last_owner else "")
            last_owner = p["owner"]
    for e in loose_edits:
        p = e.payload or {}
        if p.get("summary") and not p.get("owner"):
            add(e.ts, "work", "team", e.agent_id or "system", "Updated the case", text=_short(p.get("summary"), 280),
                chips=[{"label": f"status → {_human(p['status'])}", "tone": "info"}] if p.get("status") else [])

    # Workers: small helpers an agent sends to read records.
    for w in workers:
        res = w.result or {}
        answer = res.get("answer") or res.get("summary") or res.get("text") or ""
        if not answer and res:
            answer = str(res)[:1200]
        add(w.started_at, "worker", "data", "worker", f"Checked for {name(w.parent_agent_id)}",
            to_lane="team", to_name=name(w.parent_agent_id), to_actor=w.parent_agent_id, text=_short(w.objective, 200),
            body=f"Asked: {w.objective}\n\nAnswer: {answer}" if answer else f"Asked: {w.objective}",
            chips=[{"label": w.status, "tone": "ok" if w.status == "done" else "bad"}]
            + ([{"label": f"{w.unverified} quote(s) not found in source", "tone": "warn"}] if w.unverified else []))

    # Internal messages. Notices from the system repeat what a mail or review already shows.
    for m in msgs:
        if m.from_id == "system":
            continue
        handoff = m.kind == "task" and m.from_id != "human"
        add(m.created_at, "note", "team", m.from_id,
            f"{'Handed work to' if handoff else 'Wrote to'} {name(m.to_id)}", to_name=name(m.to_id),
            to_lane="team" if m.to_id in agents or m.to_id == "human" else None, to_actor=m.to_id,
            text=_short(m.body, 240), body=m.body or "", message_id=m.id)

    # Decision requests and the answers.
    used_mail: set[int] = set()
    for a in approvals:
        ask_mail = next((mm for mm in mail if mm.thread_id == a.mail_thread_id and mm.direction == "out"
                         and a.created_at - timedelta(minutes=1) <= mm.at <= a.created_at + ASK_MAIL_WINDOW
                         and mm.id not in used_mail), None)
        if ask_mail:
            used_mail.add(ask_mail.id)
        decider = a.decider_name or a.approver or "a person at the customer"
        opts = [{"title": f"{o.get('key', '')}. {o.get('action', '')}", "text": o.get("effect", ""),
                 "recommended": bool(a.recommended) and o.get("key") == a.recommended} for o in (a.options or [])]
        in_app = a.channel == "app" and not ask_mail  # D-054: it waits in the case panel, no mail went out
        if a.channel == "auto":  # D-057: a person's grant let the agent decide here; nobody was asked
            chosen = next((o for o in (a.options or []) if o.get("key") == a.chosen), {})
            add(a.created_at, "decision", "team", a.requested_by, f"Decided itself: option {a.chosen}",
                text=_short(chosen.get("action") or a.topic, 220),
                body="\n\n".join(x for x in (a.question, f"Why now: {a.why_now}" if a.why_now else "") if x),
                items=opts, chips=[{"label": "you let it decide here", "tone": "info"},
                                   {"label": f"nobody asked ({a.decided_by})", "tone": "ok"}],
                approval_id=a.id)
            continue
        panel = "You, in the case panel"
        add(a.created_at, "ask", "team", a.requested_by,
            "Asked you to decide, in the case panel" if in_app else f"Asked {decider} to decide", to_lane="customer",
            to_actor=f"person:{panel if in_app else decider}",
            to_name=panel if in_app else decider, text=_short(a.topic or a.question, 220),
            body="\n\n".join(x for x in (a.question, f"Why now: {a.why_now}" if a.why_now else "",
                                         f"Why this person: {a.basis}" if a.basis else "",
                                         f"After the reply: {a.after_reply}" if a.after_reply else "") if x),
            items=opts,
            chips=([{"label": f"recommends {a.recommended}", "tone": "info"}] if a.recommended else [])
            + ([{"label": "sent by mail", "tone": "ok"}] if ask_mail else [])
            + ([{"label": f"by the rules {decider} decides", "tone": "info"}] if in_app else []),
            approval_id=a.id, thread_id=a.mail_thread_id)
        if a.decided_at and a.status != "pending":
            if a.decision_email_id:
                used_mail.add(a.decision_email_id)
            if a.status == "withdrawn":
                add(a.decided_at, "decision", "team", a.requested_by, "Withdrew the request",
                    text=_short(a.answer, 240), body=a.answer or "", approval_id=a.id)
            else:
                chosen = next((o for o in (a.options or []) if o.get("key") == a.chosen), None)
                label = f"Chose {a.chosen}" if a.chosen else ("Sent it to someone else" if a.status == "redirected"
                                                              else "Answered")
                reply = next((mm for mm in mail if mm.id == a.decision_email_id), None)
                at = min(a.decided_at, reply.at) if reply else a.decided_at  # when the answer arrived
                by_panel = a.decided_by == "human" or a.decided_by.startswith("human:")
                add(at, "decision", "customer", f"person:{'You, in the case panel' if by_panel else decider}", label, to_lane="team", to_actor=a.requested_by,
                    to_name=name(a.requested_by),
                    text=_short(chosen.get("action") if chosen else a.answer, 220),
                    body=(f"Their words: “{a.answer}”" if a.answer else ""),
                    chips=[{"label": a.status, "tone": "ok" if a.status == "decided" else "warn"}]
                    + ([{"label": "followed the recommendation", "tone": "ok"} if a.chosen == a.recommended
                        else {"label": "differs from the recommendation", "tone": "warn"}]
                       if a.chosen and a.recommended else []),
                    approval_id=a.id, thread_id=a.mail_thread_id)
                nodes[-1]["actor_name"] = decider

    # The mail desk: failed checks stand on their own (the mail was stopped); passed ones go on the mail.
    passed = [c for c in checks if c.verdict == "pass"]
    for c in checks:
        if c.verdict != "fail":
            continue
        who = f" to {who_of_thread(c.thread_id)}" if c.thread_id in thread else ""
        failed = [k for k, v in (c.checks or {}).items() if v is False]
        actor = "mail-desk" if c.stage == "hard" else "checker"
        add(c.created_at, "check", "checks", actor, f"Stopped a mail from {name(c.agent_id)}{who}",
            to_lane="team", to_name=name(c.agent_id), to_actor=c.agent_id,
            text=_short(f"“{c.subject}”: {c.reasons}" if c.subject else c.reasons, 260),
            body=f"Subject: {c.subject}\n\n{c.body}" if c.body else "",
            items=[{"title": _human(k), "text": "failed"} for k in failed],
            chips=[{"label": "hard rules" if c.stage == "hard" else (c.checker_version or "checker"), "tone": "bad"}],
            thread_id=c.thread_id)

    # Drafts held for a reviewer (a manager or the founder).
    for d in drafts:
        if d.decided_at:
            ok = d.status == "approved"
            verb = ("Edited and sent" if ok and d.edited else "Approved" if ok
                    else "Withdrawn: the decision came first" if d.status == "withdrawn" else "Stopped")
            why = (d.reason or "").replace("_", " ")
            body = d.body or ""
            if d.edited:  # D-054: what the agent wrote against what the person sent
                body = f"What went out:\n{d.body}\n\nWhat {name(d.agent_id)} wrote:\n{d.original_body}"
            add(d.decided_at, "review", "checks", d.decided_by or "human",
                f"{verb} {name(d.agent_id)}'s draft to {d.to_name or 'someone'}",
                to_lane="team", to_name=name(d.agent_id), to_actor=d.agent_id,
                text=_short(" · ".join(x for x in (why, d.note or d.subject) if x), 220), body=body,
                chips=[{"label": "edited" if ok and d.edited else d.status, "tone": "ok" if ok else "bad"}]
                + ([{"label": why, "tone": "warn"}] if why else []), draft_id=d.id, thread_id=d.thread_id)

    # Mail out and in.
    for mm in mail:
        if mm.id in used_mail:
            continue
        lane = lane_of_thread(mm.thread_id)
        who = who_of_thread(mm.thread_id)
        if mm.direction == "out":
            sender = mm.agent_id or "human"
            chips = []
            for c in list(passed):
                if c.agent_id == sender and mm.at - CHECK_WINDOW <= c.created_at <= mm.at and (
                        c.thread_id == mm.thread_id or (c.subject or "").strip() == (mm.subject or "").strip()):
                    chips.append({"label": "rules ✓" if c.stage == "hard" else f"{c.checker_version or 'checker'} ✓",
                                  "tone": "ok", "why": "; ".join(_human(k) for k, v in (c.checks or {}).items() if v)})
                    passed.remove(c)
            add(mm.at, "mail_out", "team", sender, f"Wrote to {who}", to_lane=lane, to_name=who, to_actor=f"person:{who}",
                text=_short(mm.text, 240), body=f"Subject: {mm.subject}\n\n{mm.text}", chips=chips,
                thread_id=mm.thread_id)
        else:
            add(mm.at, "mail_in", lane, f"person:{who}", f"{who} replied", to_lane="team",
                to_name=name(thread[mm.thread_id].owner_agent_id) if mm.thread_id in thread else "",
                to_actor=thread[mm.thread_id].owner_agent_id if mm.thread_id in thread else None,
                text=_short(mm.text, 240), body=f"Subject: {mm.subject}\n\n{mm.text}",
                chips=[{"label": "auto-reply", "tone": "warn"}] if mm.auto_reply else [], thread_id=mm.thread_id)
            nodes[-1]["actor_name"] = who

    # The end.
    closed = next((e for e in reversed(events) if e.type == "case.closed"), None)
    if closed or case.status in ("resolved", "dropped"):
        p = (closed.payload or {}) if closed else {}
        res = p.get("resolution") or case.resolution or case.status
        proof = p.get("proof") or (case.closing_proof or {}).get("kind") or ""
        add(closed.ts if closed else (case.closed_at or case.updated_at), "closed", "team",
            (closed.agent_id if closed else None) or case.owner_agent_id or "system",
            f"Closed: {_human(res)}", text=_short(case.summary, 320), body=case.summary or "",
            chips=([{"label": f"proof: {_human(proof)}", "tone": "info"}] if proof else [])
            + ([{"label": _money(p.get("value_amount"), p.get("value_currency")), "tone": "ok"}]
               if p.get("value_amount") else []))

    nodes.sort(key=lambda n: n["ts"] or "")
    nodes = _merge_work(nodes)
    for i, n in enumerate(nodes):
        n["id"] = f"n{i}"

    # Who took part, in order of first appearance: those who acted and those who were addressed.
    actors: dict[str, dict] = {}

    def cast(aid, nm, lane):
        return actors.setdefault(aid, {"id": aid, "name": nm, "lane": lane, "count": 0, "received": 0,
                                       "title": agents[aid].title if aid in agents else ""})
    for n in nodes:
        cast(n["actor"], n["actor_name"], n["lane"])["count"] += 1
        if n["to_actor"] and n["to_actor"] != n["actor"]:
            cast(n["to_actor"], n["to_name"] or name(n["to_actor"]), n["to_lane"] or "team")["received"] += 1
    order = ("data", "team", "checks", "customer", "supplier")
    cast_list = sorted(actors.values(), key=lambda a: order.index(a["lane"]) if a["lane"] in order else 9)

    return {
        "case": {
            "id": case.id, "customer_id": case.customer_id, "title": case.title, "type": case.type,
            "type_label": _human(case.type),
            "status": case.status, "stage": case.stage, "owner": case.owner_agent_id,
            "owner_name": name(case.owner_agent_id), "value_amount": case.value_amount,
            "value_currency": case.value_currency, "summary": case.summary, "subject": case.subject or {},
            "evidence": [{"source": e.get("source", ""), "quote": _short(e.get("quote", ""), 400)}
                         for e in (case.evidence or []) if isinstance(e, dict)][:20],
            "next_action": case.next_action, "next_action_at": _iso(case.next_action_at),
            "waiting_on": case.waiting_on, "wait_reason": case.wait_reason, "deadline_at": _iso(case.deadline_at),
            "resolution": case.resolution, "closing_proof": case.closing_proof or {},
            "created_at": _iso(case.created_at), "closed_at": _iso(case.closed_at), "updated_at": _iso(case.updated_at),
            "found_by": {"id": by, "name": name(by),
                         "kind": "detector" if str(by).startswith("detector:") else "agent" if by in agents else "other"},
        },
        "objectives": [{"id": o.id, "title": o.title, "status": o.status} for o in objectives],
        "open_items": _open_items(case, approvals, threads, drafts, mail, name, who_of_thread),
        "needs_you": _needs_you(case_id),
        "actors": cast_list,
        "nodes": nodes,
    }


def _needs_you(case_id: int) -> list[dict]:
    """What waits for a person on this case (D-054), with the context to decide it here."""
    from app.runtime import inbox
    return inbox.needs_you(case_id=case_id)


def _merge_work(nodes: list[dict]) -> list[dict]:
    """Back-to-back working turns by one agent become one node; each turn stays an item."""
    out: list[dict] = []
    for n in nodes:
        last = out[-1] if out else None
        if last and n["kind"] == "work" and last["kind"] == "work" and n["actor"] == last["actor"] and n["items"]:
            last["items"] += n["items"]
            last["end_ts"] = n["ts"]
            last["text"] = n["text"] or last["text"]
            last["chips"] = n["chips"] or last["chips"]
            last["refs"]["trace_url"] = n["refs"].get("trace_url") or last["refs"].get("trace_url")
            continue
        out.append(n)
    for n in out:
        if n["kind"] == "work" and len(n["items"]) > 1:
            n["title"] = f"Worked on the case ({len(n['items'])} turns)"
    return out


def _open_items(case, approvals, threads, drafts, mail, name, who_of_thread) -> list[dict]:
    """What the case still waits for. Empty once it is closed."""
    if case.status in ("resolved", "dropped"):
        return []
    items: list[dict] = []
    for a in approvals:
        if a.status == "pending":
            items.append({"kind": "decision", "title": f"Decision from {a.decider_name or a.approver}",
                          "text": _short(a.topic or a.question, 200), "since": _iso(a.created_at),
                          "due": _iso(a.due_at), "approval_id": a.id})
    asked = {a.mail_thread_id for a in approvals if a.status == "pending"}
    last = {}
    for mm in mail:
        if mm.direction == "out" or not mm.auto_reply:
            last[mm.thread_id] = mm
    auto = {mm.thread_id for mm in mail if mm.direction == "in" and mm.auto_reply and mm.at >= last.get(mm.thread_id, mm).at}
    for t in threads:
        if t.case_id != case.id or t.status == "closed" or t.id not in last or t.id in asked:
            continue
        m = last[t.id]
        if m.direction == "out":
            items.append({"kind": "reply", "title": f"Reply from {who_of_thread(t.id)}",
                          "text": ("Only an automatic reply so far (out of office or similar). " if t.id in auto else "")
                          + _short(t.subject, 160), "since": _iso(m.at), "thread_id": t.id})
        else:
            items.append({"kind": "our_move", "title": f"{who_of_thread(t.id)} answered; our move",
                          "text": _short(m.text, 160), "since": _iso(m.at), "thread_id": t.id})
    for d in drafts:
        if d.status == "pending":
            items.append({"kind": "draft", "title": f"{name(d.agent_id)}'s draft waits for review",
                          "text": _short(d.subject, 160), "since": _iso(d.created_at), "draft_id": d.id})
    return items
