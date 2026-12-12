"""Learning from the people who approve our work (D-054).

A person on the customer's side approves, edits or rejects a held mail, or decides a decision request in the
case panel. Each of those is a label we did not have to ask for:

  1. the turn that wrote the mail gets a `human_review` score (approved 1, edited 0.5, rejected 0);
  2. the checker's trace that cleared the mail gets `checker_agrees_with_human` (the checker passed it, so it agrees
     only when the person sent it unchanged or only polished it);
  3. the mail goes into the `mail_check` gold set with a `human` label, as the checker read it;
  4. an edit or a rejection with a substantive reason is turned into one general rule by a small model, stored as a
     `guidance` claim (trust customer_staff, source human): every agent's briefing shows it, and the checker checks
     mail against it. A person can remove a rule in the panel.
  5. a decision decided in the panel scores the asking turn with `decision_agreement` (chose the recommendation).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os

from sqlalchemy import func, select

from app.core import events
from app.core.db import session
from app.core.models import Approval, now
from app.runtime import tracing

log = logging.getLogger("runtime.feedback")

LESSONS_AUTO = os.environ.get("LESSONS_AUTO", "1") != "0"  # tests turn the model call off
LESSON_MODEL = os.environ.get("LESSON_MODEL", "junior")
LESSON_VERSION = "lesson-v1"

REASON_LABEL = {
    "wrong_facts": "a fact or figure was wrong",
    "wrong_person": "it went to the wrong person",
    "commits_too_much": "it committed or conceded more than we may",
    "tone": "the tone was wrong",
    "not_needed": "the mail was not needed",
    "polish": "wording only",
    "other": "other",
}


def outcome_of(d) -> str:
    """approved | edited | rejected (a polish-only edit counts as approved)."""
    if d.status == "rejected":
        return "rejected"
    if d.edited and d.reason != "polish":
        return "edited"
    return "approved"


def human_label(d) -> str:
    """The checker's gold label: the original mail was fine to send (pass) or not (fail)."""
    return "pass" if outcome_of(d) == "approved" else "fail"


def _original(d) -> tuple[str, str]:
    return (d.original_subject or d.subject), (d.original_body or d.body)


def checker_view(d) -> str:
    """What the checker read for this mail, or the same view rebuilt from the original text."""
    from app.runtime.autonomy import checker_input, decided_decision
    from app.runtime.models import MailCheck
    if d.check_id:
        with session() as s:
            c = s.get(MailCheck, d.check_id)
        if c is not None and c.input_text:
            return c.input_text
    subject, body = _original(d)
    from app.evals.gold import _thread_before
    return checker_input(intent=d.intent or "reply", party_kind=d.party_kind, to_name=d.to_name, to_address=d.to_address,
                         subject=subject, body=body, case_id=d.case_id,
                         decision=decided_decision(d.case_id) if d.intent == "commitment" else None,
                         thread_text=_thread_before(d.thread_id, d.created_at), thread_id=d.thread_id,
                         before=d.created_at)


def record_draft_review(draft_id: int) -> dict:
    """Scores and the gold label for one decided draft. Cheap, no model call. Returns what was recorded."""
    from app.evals import gold
    from app.mail.models import MailDraft
    from app.runtime.models import MailCheck
    with session() as s:
        d = s.get(MailDraft, draft_id)
        if d is None or d.status == "pending":
            return {}
        s.expunge(d)
        check = s.get(MailCheck, d.check_id) if d.check_id else None
        if check is not None:
            s.expunge(check)
    out = outcome_of(d)
    label = human_label(d)
    why = REASON_LABEL.get(d.reason, d.reason)
    comment = f"{out}" + (f" ({why})" if why else "") + (f": {d.note[:300]}" if d.note else "")
    meta = {"evaluator": "human_review", "evaluator_version": "human", "intent": d.intent, "agent_id": d.agent_id,
            "draft_id": d.id, "case_id": d.case_id, "reason": d.reason}
    tracing.score(d.trace_id, "human_review", {"approved": 1.0, "edited": 0.5, "rejected": 0.0}[out], comment,
                  metadata=meta)
    if check is not None and check.trace_id and check.stage == "checker":
        tracing.score(check.trace_id, "checker_agrees_with_human", 1.0 if label == "pass" else 0.0,
                      f"checker passed; person: {comment}",
                      metadata={**meta, "evaluator": "checker_agrees_with_human",
                                "evaluator_version": check.checker_version})
    try:
        gold.upsert({"judge": "mail_check", "key": f"{gold._db_name()}:draft:{d.id}", "input": checker_view(d),
                     "label": label, "labeler": "human", "source": "mail_draft",
                     "note": f"{out}; {why}; {d.note}"[:1000],
                     "meta": {"decided_by": d.decided_by, "reason": d.reason, "edited": d.edited,
                              "checker_version": check.checker_version if check is not None else ""}})
    except Exception:
        log.exception("could not store the gold label of draft %s", draft_id)
    events.emit("feedback.recorded", agent_id=d.agent_id, customer_id=d.customer_id, draft_id=d.id,
                case_id=d.case_id, outcome=out, reason=d.reason)
    return {"outcome": out, "label": label}


# ---------- lessons: one general rule from a correction ----------

LESSON_SYSTEM = """\
A person at the customer reviewed an email our procurement agent was about to send to a supplier or to their own \
staff. They edited it before sending, or stopped it. Work out the general rule the agents should follow for future \
mail, so the person never has to make this correction again.

Rules:
- One sentence, imperative, that names the kind of mail or recipient it applies to ("In first requests to a \
supplier, ...", "When asking our staff for a decision, ...").
- General: no names of people or companies, no order, part or case numbers, no amounts or dates, unless the rule is \
about a threshold.
- Only what the change shows. If the change only fixes this one case's facts, or is pure wording with no pattern, \
or you cannot tell why it was made, return an empty rule.
- If one of the existing rules already says it, return an empty rule.

Return rule (or ""), and why: one short sentence that names the change you read it from."""

LESSON_SCHEMA = {
    "type": "object",
    "properties": {"rule": {"type": "string"}, "why": {"type": "string"}},
    "required": ["rule", "why"],
}


def lesson_input(d, existing: list[str]) -> str:
    subject, body = _original(d)
    parts = [f"## Mail (intent: {d.intent or 'reply'}, to {d.party_kind} {d.to_name or ''})",
             f"### What the agent wrote\nSubject: {subject}\n\n{body}"]
    if d.status == "rejected":
        parts.append("### What the person did\nStopped it; nothing was sent.")
    else:
        parts.append(f"### What the person sent instead\nSubject: {d.subject}\n\n{d.body}")
    parts.append(f"### Their reason\n{REASON_LABEL.get(d.reason, d.reason) or '(none given)'}"
                 + (f". Note: {d.note}" if d.note else ""))
    parts.append("## Existing rules\n" + ("\n".join(f"- {r}" for r in existing) or "(none)"))
    return "\n\n".join(parts)


def wants_lesson(d) -> bool:
    if d.status == "pending" or not d.customer_id:
        return False
    if d.status == "approved" and not d.edited:
        return False
    return d.reason != "polish"


async def learn_from_draft(draft_id: int) -> dict | None:
    """Ask a small model for the rule behind a correction and store it as guidance. None when there is no rule."""
    from app.knowledge import store
    from app.mail.models import MailDraft
    from app.runtime import llm
    from app.runtime.autonomy import buyer_rules
    with session() as s:
        d = s.get(MailDraft, draft_id)
        if d is not None:
            s.expunge(d)
    if d is None or not wants_lesson(d):
        return None
    r = await llm.call(model=LESSON_MODEL, system=LESSON_SYSTEM,
                       messages=[{"role": "user", "content": lesson_input(d, buyer_rules(d.customer_id))}],
                       name="lesson-from-correction", json_schema=LESSON_SCHEMA, max_tokens=1500,
                       metadata={"lesson_version": LESSON_VERSION, "draft_id": d.id, "case_id": d.case_id})
    out = json.loads(r.text)
    rule = " ".join((out.get("rule") or "").split())
    if not rule:
        return None
    op, cid = store.add_claim(d.customer_id, "customer", d.customer_id, "guidance", rule, source=f"mail_draft:{d.id}",
                              trust="customer_staff", source_kind="human", by=d.decided_by or "human")
    events.emit("knowledge.updated", customer_id=d.customer_id, what="guidance", op=op, claim_id=cid,
                statement=rule[:300], draft_id=d.id, case_id=d.case_id)
    return {"claim_id": cid, "rule": rule, "why": out.get("why", ""), "op": op, "trace_id": r.trace_id}


def after_draft_decided(draft_id: int) -> None:
    """Called once a person decided a draft: labels now, the lesson in the background."""
    try:
        record_draft_review(draft_id)
    except Exception:
        log.exception("could not record the review of draft %s", draft_id)
    if not LESSONS_AUTO:
        return

    async def run() -> None:
        try:
            await learn_from_draft(draft_id)
        except Exception:
            log.exception("could not learn from draft %s", draft_id)
    try:
        asyncio.get_running_loop().create_task(run())
    except RuntimeError:  # no loop (a script): skip the lesson
        pass


def lessons(customer_id: str | None) -> list[dict]:
    from app.knowledge.models import Claim
    with session() as s:
        q = select(Claim).where(Claim.kind == "guidance", Claim.status == "active")
        if customer_id:
            q = q.where(Claim.customer_id == customer_id)
        rows = list(s.scalars(q.order_by(Claim.id.desc())))
    return [{"id": c.id, "customer_id": c.customer_id, "rule": c.statement, "source": c.source,
             "recorded_at": c.recorded_at.isoformat() if c.recorded_at else None} for c in rows]


def drop_lesson(claim_id: int, by: str = "human") -> bool:
    from app.knowledge.models import Claim
    with session() as s:
        c = s.get(Claim, claim_id)
        if c is None or c.kind != "guidance" or c.status != "active":
            return False
        c.status, c.valid_to = "expired", now()
        customer_id = c.customer_id
    events.emit("knowledge.updated", customer_id=customer_id, what="guidance", op="removed", claim_id=claim_id, by=by)
    return True


# ---------- decisions ----------

def record_decision_review(approval_id: int) -> None:
    with session() as s:
        a = s.get(Approval, approval_id)
        if a is None or a.status != "decided":
            return
        trace_id, chosen, rec, case_id = a.trace_id, a.chosen, a.recommended, a.case_id
    tracing.score(trace_id, "decision_agreement", 1.0 if chosen and chosen == rec else 0.0,
                  f"recommended {rec}, the person chose {chosen}",
                  metadata={"evaluator": "decision_agreement", "evaluator_version": "human", "approval_id": approval_id,
                            "case_id": case_id})


# ---------- the record per intent: what autonomy would rest on ----------

def review_stats(customer_id: str | None) -> dict[str, dict]:
    """Per intent: drafts a person approved unchanged, edited, rejected; mail sent without asking."""
    from app.mail.models import MailDraft
    from app.runtime.models import MailCheck
    stats: dict[str, dict] = {}
    with session() as s:
        q = select(MailDraft).where(MailDraft.status.in_(("approved", "rejected")))
        if customer_id:
            q = q.where(MailDraft.customer_id == customer_id)
        for d in s.scalars(q):
            st = stats.setdefault(d.intent or "reply", {"approved": 0, "edited": 0, "rejected": 0, "auto_sent": 0})
            st[outcome_of(d)] += 1
        q = select(MailCheck.intent, func.count()).where(MailCheck.verdict == "pass")
        if customer_id:
            q = q.where(MailCheck.customer_id == customer_id)
        passed = dict(s.execute(q.group_by(MailCheck.intent)).all())
    for intent, n in passed.items():
        st = stats.setdefault(intent, {"approved": 0, "edited": 0, "rejected": 0, "auto_sent": 0})
        st["auto_sent"] = max(0, n - st["approved"] - st["edited"] - st["rejected"])
    for st in stats.values():
        reviewed = st["approved"] + st["edited"] + st["rejected"]
        st["reviewed"] = reviewed
        st["unchanged_rate"] = round(st["approved"] / reviewed, 3) if reviewed else None
    return stats
