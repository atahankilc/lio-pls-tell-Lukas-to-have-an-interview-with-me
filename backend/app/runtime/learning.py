"""The company learns, from people's words and from its own experience (user, D-064).

Two sources, nothing per person or per supplier in code:

1. People's words. Every mail a person at the customer writes to us is read for standing instructions (how they
   want to be asked, who owns what, what they will not act on), not only replies to decision requests
   (`delegation.learn_from_mail`). Their own words, quote-checked, as `guidance` about that person.

2. Experience. From time to time, for each counterpart we have dealt with enough (a supplier, or a person at the
   customer), a small model reads how they actually dealt with us: their mails, how fast they answered, and how our
   cases with them ended. It writes a few working patterns ("they answer within minutes but send no document before
   their internal reconciliation"; "they decide from a phone, briefly, and want fewer mails"), each backed by quotes
   from their mails that code checks. They are `behaviour` claims (trust agent_inference) about that counterpart; a
   new digest supersedes the previous one. The case briefing and who_decides show them to the agents.

Progress is kept in the event log (`learning.read`, `learning.digested`), so a restart does not read anything twice.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from contextvars import ContextVar
from datetime import timedelta
from statistics import median

from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Approval, Case, Event, now

log = logging.getLogger("runtime.learning")

AUTO = os.environ.get("LEARNING_AUTO", "1") != "0"  # tests turn the loop off
MODEL = os.environ.get("LEARNING_MODEL", "junior")
VERSION = "experience-v1"
READ_PER_TICK = int(os.environ.get("LEARNING_READ_PER_TICK", "4"))
DIGEST_EVERY = timedelta(minutes=float(os.environ.get("LEARNING_DIGEST_MINUTES", "60")))
MIN_MAILS = 3  # fewer of their mails than this is not experience yet
MIN_NEW = 2  # a new digest only after this many new mails of theirs
LAST = 15  # how many of their latest mails a digest reads
# Experiments switch the learned patterns off for one arm (evals/experience_ab.py); live turns always see them.
SHOWN: ContextVar[bool] = ContextVar("experience_shown", default=True)


def is_experience(claim) -> bool:
    return (getattr(claim, "recorded_by", "") or "").startswith("experience:")


# ---------- 1. people's words ----------

def unread_customer_mails(limit: int) -> list[int]:
    """Inbound mails from people at a customer not yet read for instructions (decision replies are read on record)."""
    from app.mail.models import MailMessage, MailThread
    with session() as s:
        done = {int((p or {}).get("email_id") or 0) for (p,) in s.execute(
            select(Event.payload).where(Event.type == "learning.read")).all()}
        done |= {e for (e,) in s.execute(select(Approval.decision_email_id).where(
            Approval.decision_email_id.is_not(None))).all()}
        rows = s.execute(select(MailMessage.id).join(MailThread, MailThread.id == MailMessage.thread_id).where(
            MailThread.kind == "customer", MailMessage.direction == "in", MailMessage.auto_reply.is_(False))
            .order_by(MailMessage.id)).all()
    return [i for (i,) in rows if i not in done][:limit]


async def read_people(limit: int = READ_PER_TICK) -> int:
    from app.mail.models import MailMessage, MailThread
    from app.runtime import delegation
    n = 0
    for email_id in unread_customer_mails(limit):
        got = []
        try:
            got = await delegation.learn_from_mail(email_id)
        except Exception:
            log.exception("could not read instructions in mail %s", email_id)
        events.emit("learning.read", email_id=email_id, stored=len(got))
        n += 1
        if got:
            with session() as s:
                m = s.get(MailMessage, email_id)
                t = s.get(MailThread, m.thread_id)
                customer_id, address = t.customer_id, m.from_address
            try:
                await delegation.consolidate(customer_id, address)
            except Exception:
                log.exception("could not merge instructions of %s", address)
    return n


# ---------- 2. experience ----------

DIGEST_SYSTEM = """You help a procurement team learn how one counterpart actually deals with them, from experience.
You get the counterpart's recent mails to the team (each with an id and time), how quickly they answered our mails,
and how the team's cases involving them have ended so far.

Write at most 5 working patterns a buyer should know before writing to them next time: how and how fast they answer,
what they will and will not do or send and when (for example only after an internal check, only in a formal
document, only on a named date), what they ask for before moving, what has moved them, and how they want to be
contacted. Each pattern must hold across more than one mail, or be stated by them as their general practice.

Rules:
- Only what the material shows. Each pattern needs one or two quotes: exact words copied from their mails, with the
  mail id.
- General: no order, part, invoice or case numbers, no amounts. Say it so it helps on the next, different matter.
- No advice on tactics beyond what the pattern implies, no judgement of the person, no guesses about motives.
- If the material shows no pattern yet, return an empty list."""

DIGEST_SCHEMA = {
    "type": "object",
    "properties": {"patterns": {"type": "array", "items": {
        "type": "object",
        "properties": {"pattern": {"type": "string"},
                       "quotes": {"type": "array", "items": {"type": "object", "properties": {
                           "email_id": {"type": "integer"}, "quote": {"type": "string"}},
                           "required": ["email_id", "quote"]}}},
        "required": ["pattern", "quotes"]}}},
    "required": ["patterns"],
}


def counterparts() -> list[dict]:
    """Every counterpart with enough of their own mails, and how many we have digested before."""
    from app.mail.models import MailMessage, MailThread
    with session() as s:
        rows = s.execute(select(MailThread.customer_id, MailThread.kind, MailThread.party_key,
                                MailThread.counterpart_name, MailMessage.from_address, MailMessage.id)
                         .join(MailMessage, MailMessage.thread_id == MailThread.id)
                         .where(MailMessage.direction == "in", MailMessage.auto_reply.is_(False),
                                MailThread.kind.in_(("supplier", "customer")),
                                MailThread.customer_id.is_not(None))).all()
        last = {}
        for (p,) in s.execute(select(Event.payload).where(Event.type == "learning.digested")).all():
            k = ((p or {}).get("subject_kind"), (p or {}).get("subject_key"))
            last[k] = max(last.get(k, 0), int((p or {}).get("upto") or 0))
    by: dict[tuple, dict] = {}
    for customer_id, kind, party, name, addr, mid in rows:
        if kind == "supplier" and party:
            key = ("supplier", party.strip().lower())
        elif kind == "customer" and addr:
            key = ("person", addr.strip().lower())
        else:
            continue
        e = by.setdefault(key, {"customer_id": customer_id, "subject_kind": key[0], "subject_key": key[1],
                                "name": name or key[1], "ids": []})
        e["ids"].append(mid)
    out = []
    for key, e in by.items():
        new = [i for i in e["ids"] if i > last.get(key, 0)]
        if len(e["ids"]) >= MIN_MAILS and len(new) >= MIN_NEW:
            out.append({**e, "new": len(new)})
    return sorted(out, key=lambda e: -e["new"])


def _material(c: dict) -> tuple[str, dict[int, str], int]:
    """Their latest mails, answer times after our mails, and how cases with them ended."""
    from app.mail.models import MailMessage, MailThread
    with session() as s:
        if c["subject_kind"] == "supplier":
            th = list(s.scalars(select(MailThread).where(MailThread.customer_id == c["customer_id"],
                                                         MailThread.party_key == c["subject_key"])))
        else:
            th = list(s.scalars(select(MailThread).where(MailThread.customer_id == c["customer_id"],
                                                         MailThread.counterpart_address == c["subject_key"])))
        tids = [t.id for t in th]
        mails = list(s.scalars(select(MailMessage).where(MailMessage.thread_id.in_(tids or [-1]))
                               .order_by(MailMessage.at)))
        case_ids = {t.case_id for t in th if t.case_id}
        cs = list(s.scalars(select(Case).where(Case.id.in_(case_ids or [-1]))))
    theirs = [m for m in mails if m.direction == "in" and not m.auto_reply
              and (c["subject_kind"] == "supplier" or (m.from_address or "").lower() == c["subject_key"])]
    waits, last_out = [], {}
    for m in mails:
        if m.direction == "out":
            last_out.setdefault(m.thread_id, m.at)
        elif m in theirs and m.thread_id in last_out:
            waits.append((m.at - last_out.pop(m.thread_id)).total_seconds() / 60)
    recent = theirs[-LAST:]
    texts = {m.id: m.text or "" for m in recent}
    ended = [f"{x.type}: {x.resolution}" for x in cs if x.stage == "closed"]
    lines = [f"Counterpart: {c['name']} ({c['subject_kind']})",
             f"Their mails to us: {len(theirs)}; our mails to them: {sum(1 for m in mails if m.direction == 'out')}",
             f"Median minutes from our mail to their answer: {round(median(waits)) if waits else '-'}",
             f"Cases with them: {len(cs)} ({sum(1 for x in cs if x.stage != 'closed')} open); ended: "
             + ("; ".join(ended) or "none yet"), "", "Their latest mails:"]
    for m in recent:
        lines.append(f"--- mail #{m.id}, {m.at:%a %d %b %H:%M} ---\n{(m.text or '')[:1500]}")
    return "\n".join(lines), texts, (recent[-1].id if recent else 0)


async def digest(c: dict) -> list[dict]:
    """Learn the working patterns of one counterpart; supersede the previous digest. Returns what was stored."""
    from app.knowledge import store
    from app.knowledge.ingest import norm, quote_ok
    from app.knowledge.models import Claim
    from app.runtime import llm
    material, texts, upto = _material(c)
    if not texts:
        return []
    r = await llm.call(model=MODEL, system=DIGEST_SYSTEM, messages=[{"role": "user", "content": material}],
                       name="experience-digest", json_schema=DIGEST_SCHEMA, max_tokens=6000, effort="low",
                       metadata={"version": VERSION, "subject": f"{c['subject_kind']}:{c['subject_key']}"})
    try:
        patterns = json.loads(r.text or "{}").get("patterns") or []
    except json.JSONDecodeError:  # a cut-off answer: try again at the next digest
        log.warning("experience digest for %s was not JSON (%d chars)", c["subject_key"], len(r.text or ""))
        return []
    keep = []
    for p in patterns[:5]:
        pattern = " ".join((p.get("pattern") or "").split())
        quotes = [(q.get("email_id"), " ".join((q.get("quote") or "").split())) for q in p.get("quotes") or []]
        quotes = [(i, q) for i, q in quotes if i in texts and q and quote_ok(q, norm(texts[i]))]
        if pattern and quotes:  # no words of theirs, no pattern
            keep.append((pattern, quotes))
    stored = []
    with session() as s:
        old = list(s.scalars(select(Claim).where(Claim.customer_id == c["customer_id"],
                                                 Claim.subject_kind == c["subject_kind"],
                                                 Claim.subject_key == c["subject_key"], Claim.kind == "behaviour",
                                                 Claim.status == "active",
                                                 Claim.recorded_by.like("experience:%"))))
    new_ids = []
    for pattern, quotes in keep:
        cite = "; ".join(f'"{q}" (mail #{i})' for i, q in quotes[:2])
        op, cid = store.add_claim(c["customer_id"], c["subject_kind"], c["subject_key"], "behaviour",
                                  f"{pattern} — {cite}", source=" | ".join(f"email:{i}" for i, _ in quotes),
                                  trust="agent_inference", source_kind="experience", by=f"experience:{VERSION}")
        new_ids.append(cid)
        stored.append({"claim_id": cid, "pattern": pattern, "op": op})
    if keep:
        with session() as s:
            for o in old:
                if o.id not in new_ids:
                    row = s.get(Claim, o.id)
                    row.status, row.superseded_by, row.valid_to = "superseded", (new_ids[0] if new_ids else None), now()
    events.emit("learning.digested", customer_id=c["customer_id"], subject_kind=c["subject_kind"],
                subject_key=c["subject_key"], name=c["name"], upto=upto, patterns=[x["pattern"][:200] for x in stored],
                trace_id=getattr(r, "trace_id", None))
    if stored:
        events.emit("knowledge.updated", customer_id=c["customer_id"], what="experience", op="digested",
                    subject=c["name"], subject_kind=c["subject_kind"], count=len(stored),
                    statement=stored[0]["pattern"][:300])
    return stored


async def digest_due(limit: int = 3) -> int:
    n = 0
    for c in counterparts()[:limit]:
        try:
            await digest(c)
        except Exception:
            log.exception("experience digest failed for %s", c["subject_key"])
        n += 1
    return n


async def loop() -> None:
    """Read people's new mails every minute; digest experience every DIGEST_EVERY. Only while the company runs."""
    from app.runtime import scheduler
    last_digest = None
    while True:
        await asyncio.sleep(60)
        if not scheduler.state.get("running"):
            continue
        try:
            await read_people()
            if last_digest is None or now() - last_digest >= DIGEST_EVERY:
                last_digest = now()
                await digest_due()
        except Exception:
            log.warning("learning tick failed", exc_info=True)
