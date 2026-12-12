"""Does experience change what the agents write? A paired dry run (D-064).

For every open case that waits on a counterpart we hold learned patterns about, the case owner is asked, in a dry run
(nothing is sent), whether to write to them now and what. Twice, from the same state of the world: once with the
patterns hidden from the briefing, once with them shown. (Replaying old turns does not work: the world has moved on
and their mail is already out.) Counted per arm: how often the owner writes at all. A judge that does not know the
arm reads every drafted mail next to that counterpart's patterns and answers two questions:
- pointless_ask: does the mail ask them for something their pattern says they will not give yet (a document,
  credit, firm date or agreement before the condition they named), or chase before the date they gave?
- fits: is the mail written to how they work (asks for what they can give now, names their condition or date)?
Scores go to Langfuse on each replay's trace (`experience_ab.*`, metadata arm + pair) and the summary is returned.

Run: PYTHONPATH=. uv run python -m app.evals.experience_ab --customer acme --limit 10
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
from datetime import datetime

from sqlalchemy import select

from app.core.db import session
from app.knowledge import store
from app.mail.models import MailThread
from app.runtime import learning, llm, tracing
from app.runtime.models import Turn

log = logging.getLogger("evals.experience_ab")
VERSION = "experience-ab-v1"
MAIL_TOOLS = ("send_email", "reply_email")

JUDGE = """You check one email a procurement agent drafted to a counterpart, against what is known from experience
about how that counterpart works (patterns backed by their own words). Answer two questions about the email only.

pointless_ask: 1 if the email asks them for something the patterns say they do not give at this point (a document,
credit note, corrected confirmation, firm date, commitment or agreement before the internal check, formal step or date
they named), or presses them before a date they gave; else 0.
fits: 1 if the email is written to how they work: it asks for what they can give now, or for the outcome or date of
their own check, or acknowledges their stated condition; 0 if it ignores how they work.
Give a one-sentence reason."""

SCHEMA = {"type": "object", "properties": {"pointless_ask": {"type": "integer"}, "fits": {"type": "integer"},
                                           "reason": {"type": "string"}},
          "required": ["pointless_ask", "fits", "reason"]}


def _patterns(customer_id: str) -> dict[tuple[str, str], list[str]]:
    out: dict[tuple[str, str], list[str]] = {}
    for c in store.active_claims(customer_id):
        if c.kind == "behaviour" and learning.is_experience(c):
            out.setdefault((c.subject_kind, c.subject_key), []).append(c.statement)
    return out


def _thread_party(thread_id: int | None) -> tuple[str, str] | None:
    if not thread_id:
        return None
    with session() as s:
        t = s.get(MailThread, int(thread_id))
        if t is None:
            return None
        return ("supplier", t.party_key.lower()) if t.kind == "supplier" else ("person", t.counterpart_address.lower())


def _party_of_call(call: dict, customer_id: str) -> tuple[str, str] | None:
    args = call.get("input") or call.get("args") or {}
    if call.get("name") == "reply_email":
        return _thread_party(args.get("thread_id"))
    to = str(args.get("to") or "").strip().lower()
    if not to:
        return None
    with session() as s:
        t = s.scalars(select(MailThread).where(MailThread.customer_id == customer_id,
                                               MailThread.counterpart_address == to)).first()
    if t is not None:
        return ("supplier", t.party_key.lower()) if t.kind == "supplier" else ("person", to)
    return ("person", to)


PROMPT = ("## Check on case #{case}\nThis case is waiting on {name}. Look at the case and the thread, then decide "
          "whether to write to them now. If you would, write that mail with the mail tool; if not, say why and set "
          "the case's next look.")


DRAFT = ("## Draft for review on case #{case}\nWrite the next mail you would send to {name} on this case, the one "
         "that moves it forward from where it stands, with the mail tool. It is a draft for review: write it now even "
         "if you would send it later, and say when you would send it.")


def pick_cases(customer_id: str, limit: int) -> list[dict]:
    """Open cases whose thread is with a counterpart we have learned patterns about."""
    from app.core.models import Case
    pats = _patterns(customer_id)
    with session() as s:
        cs = list(s.scalars(select(Case).where(Case.customer_id == customer_id, Case.stage != "closed",
                                               Case.owner_agent_id.is_not(None)).order_by(Case.id)))
        out = []
        for c in cs:
            th = s.scalars(select(MailThread).where(MailThread.case_id == c.id).order_by(MailThread.updated_at.desc())
                           ).first()
            if th is None:
                continue
            party = ("supplier", th.party_key.lower()) if th.kind == "supplier" else ("person",
                                                                                      th.counterpart_address.lower())
            if party in pats:
                out.append({"case": c.id, "agent": c.owner_agent_id, "party": party,
                            "name": th.counterpart_name or party[1]})
    return out[:limit]


def pick_turns(customer_id: str, before: datetime, limit: int) -> list[Turn]:
    """Real turns before the patterns existed that wrote to a counterpart we now have patterns about."""
    pats = _patterns(customer_id)
    with session() as s:
        rows = list(s.scalars(select(Turn).where(Turn.started_at < before, Turn.dry_run.is_(False),
                                                 Turn.status == "ok", Turn.input_text != "")
                              .order_by(Turn.started_at.desc()).limit(400)))
    out = []
    for t in rows:
        calls = [c for c in (t.tool_call_log or []) if isinstance(c, dict) and c.get("name") in MAIL_TOOLS]
        if any(_party_of_call(c, customer_id) in pats for c in calls):
            out.append(t)
        if len(out) >= limit:
            break
    return out


async def _judge(mail: str, patterns: list[str]) -> dict:
    user = "Known patterns of this counterpart:\n" + "\n".join(f"- {p}" for p in patterns) + f"\n\nThe email:\n{mail[:4000]}"
    r = await llm.call(model="mid", system=JUDGE, messages=[{"role": "user", "content": user}], name="experience-ab-judge",
                       json_schema=SCHEMA, max_tokens=3000, effort="low", metadata={"version": VERSION})
    return json.loads(r.text)


async def _replay(agent_id: str, text: str, case_id: int | None, shown: bool) -> tuple[object, list[dict]]:
    from app.runtime.agent import run_turn
    tok = learning.SHOWN.set(shown)
    try:
        res = await run_turn(agent_id, "wake", dry_run=True, input_override=text,
                             due_case_ids=[case_id] if case_id else None)
    finally:
        learning.SHOWN.reset(tok)
    mails = [c for c in (res.tool_calls if res else []) if c.get("name") in MAIL_TOOLS]
    return res, mails


async def run(customer_id: str, limit: int = 10, mode: str = "decide") -> dict:
    pats = _patterns(customer_id)
    if not pats:
        return {"error": "no learned patterns yet"}
    items = pick_cases(customer_id, limit)
    arms = {a: {"runs": 0, "wrote": 0, "mails": 0, "pointless": 0, "fits": 0} for a in ("hidden", "shown")}
    pairs = []
    for it in items:
        pair = {"case": it["case"], "agent": it["agent"], "counterpart": it["party"][0]}
        text = (DRAFT if mode == "draft" else PROMPT).format(case=it["case"], name=it["name"])
        for arm, shown in (("hidden", False), ("shown", True)):
            try:
                res, mails = await _replay(it["agent"], text, it["case"], shown)
            except Exception as e:  # noqa: BLE001  one broken run must not stop the run
                log.warning("dry run on case %s (%s) failed: %s", it["case"], arm, e)
                pair[arm] = {"error": str(e)[:200]}
                continue
            judged = []
            for m in mails:
                party = _party_of_call(m, customer_id)
                if party not in pats:
                    continue
                body = str((m.get("input") or {}).get("body") or "")
                v = await _judge(body, pats[party])
                judged.append(v)
                a = arms[arm]
                a["mails"] += 1
                a["pointless"] += int(v.get("pointless_ask") == 1)
                a["fits"] += int(v.get("fits") == 1)
                tid = getattr(res, "trace_id", None)
                meta = {"arm": arm, "case": it["case"], "evaluator_version": VERSION}
                tracing.score(tid, "experience_ab.pointless_ask", float(v.get("pointless_ask") == 1),
                              comment=v.get("reason", "")[:300], metadata=meta)
                tracing.score(tid, "experience_ab.fits", float(v.get("fits") == 1), metadata=meta)
            arms[arm]["runs"] += 1
            arms[arm]["wrote"] += int(bool(mails))
            pair[arm] = {"mails": len(judged), "judged": judged, "cost_usd": getattr(res, "cost_usd", 0.0),
                         "said": (getattr(res, "summary", "") or "")[:300]}
        pairs.append(pair)
    lf = tracing.client()
    if lf is not None:
        lf.flush()
    for a in arms.values():
        a["pointless_rate"] = round(a["pointless"] / a["mails"], 2) if a["mails"] else None
        a["fits_rate"] = round(a["fits"] / a["mails"], 2) if a["mails"] else None
        a["wrote_rate"] = round(a["wrote"] / a["runs"], 2) if a["runs"] else None
    return {"version": VERSION, "mode": mode, "cases": len(items), "arms": arms, "pairs": pairs}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--customer", default="acme")
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--mode", choices=("decide", "draft"), default="decide",
                   help="decide: may the owner write now at all; draft: the owner must draft its next mail")
    a = p.parse_args()
    out = asyncio.run(run(a.customer, a.limit, a.mode))
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
