"""Learning what a decider wants to be asked for (D-056).

Deciders answer one request and, in passing, say how they want the next ones handled: "any spend or date change
comes back to me", "pursue no-cost splits", "bring me firm dates plus any cost". Nothing kept those words, so the
same person was asked the same kind of question again and again.

After a decider's reply is recorded, a small model reads it and keeps only the instructions that reach beyond this
one case, each with the decider's own words. A quote that is not in the mail is dropped (code check, no judge).
They are stored as `guidance` claims about that person (trust customer_staff, source the mail), so they can be
corrected or superseded like any other knowledge, and `who_decides` shows them next to the customer's written rules
and the person's current load. Nothing here knows a customer, a person or a threshold.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import timedelta
from statistics import median

from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Approval, now

log = logging.getLogger("runtime.delegation")

AUTO = os.environ.get("DELEGATION_AUTO", "1") != "0"  # tests turn the model call off
MODEL = os.environ.get("DELEGATION_MODEL", "junior")
VERSION = "standing-v5"

HOW_WE_WORK = """How our team works, so you can read their words right: we write to suppliers and to the customer's
people from our own procurement inbox, never in a customer employee's name. A mail that commits the customer waits
until a person on the customer's side has approved it. So "I want to see messages before they go out" or "X owns
the supplier conversation" is met by that approval step: record it as what that person wants to review or own, never
as a rule that stops us from writing to a supplier or that sends our mail through them. Write it as "<person> owns
<the topic>; they review our mail on it in the approval step", never as "route/send messages to <person>" or
"<person> handles supplier messages". Likewise "get Y to approve it, then send me the request" means "Y approves
<the thing>; <person> does not": write who approves what, never a condition on writing to someone ("before you send
<person> ..."). An instruction limits what
we may agree to, accept, spend or claim; it does not forbid asking, checking or chasing."""

SYSTEM = """You read one mail a person at our customer wrote to their procurement team (us): a reply to a decision
request, or any other mail.

Find the standing instructions in it: what they say about how requests like this should be handled from now on,
beyond this one case. For example what may be done without asking them (because it commits nothing), what must come
back to them, what they want to see before they decide, who owns a kind of question, or how and when they want to
hear from us (which mails they do not want, whom to ask instead, what they will not act on).

Rules:
- Only what they wrote. Each instruction needs a quote: their exact words, copied from the reply.
- General: say it so it applies to other cases ("No-cost requests to a supplier for earlier or split delivery may be
  pursued without asking; any spend or date acceptance comes back to them."). No order, part or case numbers.
- Leave out the choice itself (A, B, "go ahead") and anything that only concerns this case.
- Leave out mood, jokes and remarks about their day. But a complaint about how we work with them is an instruction
  when it says what to do instead ("not another email trail", "X owns that"): keep it as the instruction.
- If the reply has no standing instruction, return an empty list.
- If one of the instructions already known about this person says the same, leave it out.

""" + HOW_WE_WORK

SCHEMA = {
    "type": "object",
    "properties": {"instructions": {"type": "array", "items": {
        "type": "object",
        "properties": {"rule": {"type": "string"}, "quote": {"type": "string"}},
        "required": ["rule", "quote"]}}},
    "required": ["instructions"],
}


def person_key(address: str) -> str:
    return (address or "").strip().lower()


def known(customer_id: str, address: str) -> list:
    from app.knowledge import store
    return [c for c in store.active_claims(customer_id, "person", person_key(address)) if c.kind == "guidance"]


async def learn_from_reply(approval_id: int) -> list[dict]:
    """Read the decider's reply to a recorded request and store its standing instructions. Returns what was stored."""
    from app.mail.models import MailMessage
    with session() as s:
        a = s.get(Approval, approval_id)
        m = s.get(MailMessage, a.decision_email_id) if a is not None and a.decision_email_id else None
        if a is None or m is None or m.direction != "in" or m.auto_reply:
            return []
        customer_id, address, who = a.customer_id, m.from_address, a.decider_name or a.approver
        text, email_id, topic = m.text or "", m.id, a.topic or ""
    return await _learn(customer_id, address, who, text, email_id, f"Decision request topic: {topic}")


async def learn_from_mail(email_id: int) -> list[dict]:
    """Any mail a person at the customer wrote to us, not only a decision reply (D-064): what they say about how to
    work with them counts wherever they say it."""
    from app.mail.models import MailMessage, MailThread
    with session() as s:
        m = s.get(MailMessage, email_id)
        t = s.get(MailThread, m.thread_id) if m is not None else None
        if m is None or t is None or m.direction != "in" or m.auto_reply or t.kind != "customer" or not t.customer_id:
            return []
        customer_id, address, who = t.customer_id, m.from_address, t.counterpart_name or m.from_address
        text, subject = m.text or "", t.subject or ""
    return await _learn(customer_id, address, who, text, email_id, f"Thread subject: {subject}")


async def _learn(customer_id: str, address: str, who: str, text: str, email_id: int, context: str) -> list[dict]:
    from app.knowledge import store
    from app.knowledge.ingest import norm, quote_ok
    from app.runtime import llm
    if not text.strip():
        return []
    have = known(customer_id, address)
    user = (f"{context}\n\nTheir mail (email #{email_id}):\n{text[:6000]}\n\n"
            "Instructions already known about this person:\n"
            + ("\n".join(f"- {c.statement}" for c in have) or "(none)"))
    r = await llm.call(model=MODEL, system=SYSTEM, messages=[{"role": "user", "content": user}],
                       name="standing-instructions", json_schema=SCHEMA, max_tokens=1500,
                       metadata={"version": VERSION, "email_id": email_id})
    out = json.loads(r.text).get("instructions") or []
    tnorm = norm(text)
    stored = []
    for item in out:
        rule, quote = " ".join((item.get("rule") or "").split()), " ".join((item.get("quote") or "").split())
        if not rule or not quote or not quote_ok(quote, tnorm):
            continue  # no words of theirs, no instruction
        op, cid = store.add_claim(customer_id, "person", person_key(address), "guidance",
                                  f'{rule} ("{quote}")', source=f"email:{email_id}", trust="customer_staff",
                                  source_kind="mail", by=f"delegation:{VERSION}")
        if op != "noop":
            stored.append({"claim_id": cid, "rule": rule, "op": op})
            events.emit("knowledge.updated", customer_id=customer_id, what="standing_instruction", op=op,
                        claim_id=cid, statement=rule[:300], person=who, email_id=email_id)
    return stored


def after_reply_recorded(approval_id: int) -> None:
    """Called when record_decision stored a reply: the reading happens in the background."""
    if not AUTO:
        return

    async def run() -> None:
        try:
            got = await learn_from_reply(approval_id)
            if got:
                with session() as s:
                    a = s.get(Approval, approval_id)
                    customer_id, address = a.customer_id, a.decided_by or a.decider_address
                await consolidate(customer_id, address)
        except Exception:
            log.exception("could not read standing instructions from request %s", approval_id)
    try:
        asyncio.get_running_loop().create_task(run())
    except RuntimeError:  # no loop (a script)
        pass


def load_of(address: str) -> dict:
    """How busy a decider is with our requests, from the database: what waits on them, how much they answered in
    the last hour, how fast they answer, and how many we asked in the last hour."""
    addr = person_key(address)
    t = now()
    with session() as s:
        rows = list(s.scalars(select(Approval).where(Approval.decider_address == addr)))
    pending = [a for a in rows if a.status == "pending"]
    hour = t - timedelta(hours=1)
    answered = [a for a in rows if a.decided_at and a.status in ("decided", "redirected")]
    mins = [(a.decided_at - a.created_at).total_seconds() / 60 for a in answered if a.created_at]
    return {"pending": len(pending), "overdue": sum(1 for a in pending if a.due_at and a.due_at <= t),
            "asked_last_hour": sum(1 for a in rows if a.created_at and a.created_at >= hour),
            "answered_last_hour": sum(1 for a in answered if a.decided_at >= hour),
            "median_answer_minutes": round(median(mins), 1) if mins else None,
            "redirected": [a.answer[:160] for a in rows if a.status == "redirected" and a.decided_by
                           and person_key(a.decided_by) == addr][-3:]}


def describe(customer_id: str, address: str) -> str:
    """The lines who_decides adds for one person: their load and what they told us about being asked."""
    if not address:
        return ""
    ld = load_of(address)
    lines = [f"  Load: {ld['pending']} of our requests waiting on them ({ld['overdue']} overdue); asked "
             f"{ld['asked_last_hour']} and answered {ld['answered_last_hour']} in the last hour; median answer "
             f"{ld['median_answer_minutes'] if ld['median_answer_minutes'] is not None else '-'} min."]
    for r in ld["redirected"]:
        lines.append(f"  They redirected a request before: \"{r}\"")
    from app.knowledge import store
    from app.runtime import learning
    seen = [c for c in store.active_claims(customer_id, "person", person_key(address))
            if c.kind == "behaviour" and learning.is_experience(c)] if learning.SHOWN.get() else []
    if seen:
        lines.append("  How they have dealt with us so far (learned from their mails, D-064):")
        lines += [f"  - {c.statement} [claim #{c.id}]" for c in seen[:5]]
    rules = known(customer_id, address)
    if rules:
        lines.append("  What they told us about being asked (act within it; ask them only for what it leaves to them):")
        lines += [f"  - {c.statement} [claim #{c.id}, {c.source}]" for c in rules[:12]]
    return "\n".join(lines)


# ---------- keeping it short ----------

KEEP = int(os.environ.get("DELEGATION_KEEP", "8"))  # how many instructions per person a decision request can carry

MERGE_SYSTEM = """You get everything a manager at our customer has told our procurement team about how to handle
requests to them, one instruction per line, each with their own words in quotes and an id.

Our team uses this to decide, before writing to them, whether to ask them at all, whom else to ask, and what to put
in front of them. Merge the lines into at most {keep} short instructions, in this order of importance:
1. What may be done without asking them (it commits nothing), and which questions belong to someone else (name the
   person or role they named).
2. What must come back to them before anyone acts (money, dates, terms, notices, settlements).
3. What they want in a request when it does come to them.
Each instruction is one concrete sentence a colleague can act on, as specific as their words; never fold a
permission or a named owner into a general sentence. Keep one or two of their quotes, copied exactly from the lines
you were given, and list the ids of every line it covers. Combine lines that say the same thing; the newer line wins
when two conflict. A line that only concerned one case may be listed as dropped. Every id must be covered once.

""" + HOW_WE_WORK

MERGE_SCHEMA = {
    "type": "object",
    "properties": {
        "merged": {"type": "array", "items": {"type": "object", "properties": {
            "rule": {"type": "string"}, "quotes": {"type": "array", "items": {"type": "string"}},
            "ids": {"type": "array", "items": {"type": "integer"}}}, "required": ["rule", "quotes", "ids"]}},
        "dropped": {"type": "array", "items": {"type": "integer"}},
    },
    "required": ["merged", "dropped"],
}


async def consolidate(customer_id: str, address: str) -> dict | None:
    """Merge a person's instructions into a short set whenever new ones came in. Old ones are superseded, not deleted; a
    merged instruction whose quotes are not in the lines it covers is not stored, and its lines stay."""
    from app.knowledge.ingest import norm
    from app.knowledge.models import Claim
    from app.knowledge.store import CRITICALITY
    from app.runtime import llm
    have = known(customer_id, address)
    if len(have) < 2 or all(c.recorded_by.endswith(":merge") for c in have):
        return None  # nothing new to fold in
    by_id = {c.id: c for c in have}
    user = "\n".join(f"#{c.id} [{c.recorded_at:%d %b %H:%M}] {c.statement}" for c in sorted(have, key=lambda c: c.id))
    r = await llm.call(model=MODEL, system=MERGE_SYSTEM.format(keep=KEEP),
                       messages=[{"role": "user", "content": user}], name="standing-instructions-merge",
                       json_schema=MERGE_SCHEMA, max_tokens=12000,
                       metadata={"version": VERSION, "person": person_key(address), "n": len(have)})
    out = json.loads(r.text)
    merged, retired = [], {}
    for m in out.get("merged") or []:
        ids = [i for i in m.get("ids") or [] if i in by_id]
        quotes = [" ".join(q.split()) for q in m.get("quotes") or [] if q.strip()]
        covered = norm(" ".join(by_id[i].statement for i in ids))
        if not ids or not quotes or not all(norm(q) in covered for q in quotes):
            continue  # a merged rule must carry their words from the lines it replaces
        merged.append((" ".join((m.get("rule") or "").split()), quotes, ids))
    with session() as s:
        for rule, quotes, ids in merged:
            sources = " | ".join(dict.fromkeys(by_id[i].source for i in ids))
            c = Claim(customer_id=customer_id, subject_kind="person", subject_key=person_key(address), kind="guidance",
                      statement=f'{rule} (' + "; ".join(f'"{q}"' for q in quotes) + ")", criticality=CRITICALITY["guidance"],
                      trust="customer_staff", confidence=1.0, source_kind="mail", source=sources[:500],
                      recorded_by=f"delegation:{VERSION}:merge")
            s.add(c)
            s.flush()
            for i in ids:
                retired[i] = c.id
        for i in [i for i in out.get("dropped") or [] if i in by_id and i not in retired]:
            retired[i] = None
        for i, new in retired.items():
            old = s.get(Claim, i)
            old.status, old.superseded_by, old.valid_to = "superseded", new, now()
    events.emit("knowledge.updated", customer_id=customer_id, what="standing_instructions_merged",
                person=person_key(address), before=len(have), after=len(have) - len(retired) + len(merged))
    return {"before": len(have), "merged": len(merged), "retired": len(retired)}
