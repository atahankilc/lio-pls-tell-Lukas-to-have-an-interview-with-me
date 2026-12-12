"""Autonomy by the risk of the action (D-023): intents, tiers, hard checks, the clean-context checker.

Every outgoing mail declares an intent. `gate()` runs before anything is sent:
  1. hard checks in code (intent fits the recipient, a commitment needs a decided decision,
     decision requests only through request_decision),
  2. for tier 1 and 2 the checker: one cheap-model call that sees only the mail, the case card
     and the thread, and answers a fixed checklist.
Every result is stored in `mail_checks` and scored on the turn's trace.
"""
import contextvars
import json
import logging
import os

from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Approval, Case
from app.runtime.models import ActionPolicy, MailCheck

log = logging.getLogger("runtime.autonomy")

CHECKER_VERSION = "checker-v7"  # v6: also checks the rules the customer's people set by correcting mail (D-054)
# v7: each rule names who set it; a person's remark on who approves does not outrank the written policy
CHECKER_MODEL = os.environ.get("MAIL_CHECKER_MODEL", "junior")  # a tier or provider:model

# intent -> the party kinds it may go to
INTENTS: dict[str, tuple[str, ...]] = {
    "status_request": ("supplier",),
    "info_request": ("supplier",),
    "question": ("customer",),
    "decision_request": ("customer",),
    "commitment": ("supplier",),
    "reply": ("supplier", "customer", "unknown"),
}
INTENT_HELP = (
    "status_request (supplier: confirmation, ship date, delivery status, a document we lack); "
    "info_request (supplier: corrected price or confirmation, credit note, 8D, capacity, quote, clarification); "
    "question (customer staff: a fact that is in none of our files, never a record we have, never who is authorised); "
    "commitment (supplier: carries out an option the customer's decider chose, recorded with record_decision); "
    "reply (answers only what the other side asked in this thread). Decision requests go only through request_decision.")


class Refused(Exception):
    """The mail may not go out; the message says why and what to do instead."""


# Rehearsal (D-067): inside a config experiment a mail tool runs every check, the checker included, but nothing is
# sent, stored or scored on production. Set to a list; each check outcome is appended to it instead of `mail_checks`.
REHEARSAL: contextvars.ContextVar[list | None] = contextvars.ContextVar("mail_rehearsal", default=None)


def rehearsing() -> bool:
    return REHEARSAL.get() is not None


def policy_for(intent: str, customer_id: str | None) -> ActionPolicy | None:
    with session() as s:
        rows = list(s.scalars(select(ActionPolicy).where(ActionPolicy.intent == intent)))
    own = [r for r in rows if r.customer_id and r.customer_id == customer_id]
    default = [r for r in rows if r.customer_id is None]
    return (own or default or [None])[0]


def tier_for(intent: str, customer_id: str | None) -> int:
    pick = policy_for(intent, customer_id)
    return pick.tier if pick else 2  # an intent without a policy is treated as the riskiest


SCOPES = ("case", "supplier", "person", "agent", "customer")


def grant_for(customer_id: str | None, *, case_id: int | None = None, party_kind: str = "", party_key: str = "",
              to_address: str = "", agent_id: str | None = None):
    """The person's standing "no need to ask me" that covers this mail (D-055), or None."""
    from app.runtime.models import AutonomyGrant
    wanted = [("customer", customer_id or "")]
    if case_id:
        wanted.append(("case", str(case_id)))
    if party_kind == "supplier" and party_key:
        wanted.append(("supplier", party_key.strip().lower()))
    if to_address:
        wanted.append(("person", to_address.strip().lower()))
    if agent_id:
        wanted.append(("agent", agent_id))
    with session() as s:
        rows = list(s.scalars(select(AutonomyGrant).where(AutonomyGrant.revoked_at.is_(None))))
    for g in rows:
        if g.customer_id and customer_id and g.customer_id != customer_id:
            continue
        if (g.scope, g.key) in wanted and g.key:
            return g
    return None


def grant(scope: str, key: str, *, customer_id: str | None, label: str = "", by: str = "human", reason: str = ""):
    from app.runtime.models import AutonomyGrant
    if scope not in SCOPES:
        raise ValueError(f"scope must be one of {SCOPES}")
    key = str(key).strip()
    key = key if scope in ("agent", "case", "customer") else key.lower()
    if not key:
        raise ValueError("key is empty")
    with session() as s:
        g = s.scalars(select(AutonomyGrant).where(AutonomyGrant.scope == scope, AutonomyGrant.key == key,
                                                  AutonomyGrant.revoked_at.is_(None))).first()
        if g is None:
            g = AutonomyGrant(customer_id=customer_id, scope=scope, key=key, label=label, granted_by=by, reason=reason)
            s.add(g)
            s.flush()
        s.expunge(g)
    events.emit("autonomy.granted", customer_id=customer_id, scope=scope, key=key, label=label, grant_id=g.id, by=by)
    return g


def revoke(grant_id: int, by: str = "human") -> bool:
    from app.core.models import now
    from app.runtime.models import AutonomyGrant
    with session() as s:
        g = s.get(AutonomyGrant, grant_id)
        if g is None or g.revoked_at is not None:
            return False
        g.revoked_at = now()
        customer_id, scope, key = g.customer_id, g.scope, g.key
    events.emit("autonomy.revoked", customer_id=customer_id, scope=scope, key=key, grant_id=grant_id, by=by)
    return True


def draft_grant(d):
    """The grant that covers a held draft now, or None. A price offer is never covered (D-057)."""
    if d.offer:
        return None
    return grant_for(d.customer_id, case_id=d.case_id, party_kind=d.party_kind, party_key=(d.party_key or "").lower(),
                     to_address=d.to_address, agent_id=d.agent_id)


def drafts_covered(grant_id: int) -> list[int]:
    from app.mail.models import MailDraft
    with session() as s:
        pending = list(s.scalars(select(MailDraft).where(MailDraft.status == "pending").order_by(MailDraft.id)))
        for d in pending:
            s.expunge(d)
    out = []
    for d in pending:
        g = draft_grant(d)
        if g is not None and g.id == grant_id:
            out.append(d.id)
    return out


async def release(grant_id: int, draft_ids: list[int] | None = None) -> dict[int, str]:
    """Held mail the new grant covers goes out now (D-057), each after the checks run again on it; one that fails
    them stays held for a person."""
    from app.mail import service
    out: dict[int, str] = {}
    for did in draft_ids if draft_ids is not None else drafts_covered(grant_id):
        try:
            await service.decide_draft(did, approve=True, by=f"grant:{grant_id}", recheck=True,
                                       note="sent under the customer's standing permission")
            out[did] = "sent"
        except Exception as e:  # noqa: BLE001 - one refused draft must not stop the others
            out[did] = f"held: {e}"[:300]
            events.emit("autonomy.release_held", grant_id=grant_id, draft_id=did, reason=out[did])
    events.emit("autonomy.released", grant_id=grant_id, results={str(k): v for k, v in out.items()})
    return out


def hold_for(intent: str, customer_id: str | None, *, thread_intent: str = "", offer: bool = False,
             case_id: int | None = None, party_kind: str = "", party_key: str = "", to_address: str = "",
             agent_id: str | None = None) -> bool:
    """Does a mail that passed every check still wait for a person (D-054)? A reply inherits its thread's intent; a
    price offer always waits. An intent without a policy waits. A person's grant on the case, supplier, recipient,
    agent or customer lets it go (D-055)."""
    if offer:
        return True
    if grant_for(customer_id, case_id=case_id, party_kind=party_kind, party_key=party_key, to_address=to_address,
                 agent_id=agent_id) is not None:
        return False
    for i in [intent] + ([thread_intent] if intent == "reply" and thread_intent else []):
        pick = policy_for(i, customer_id)
        if pick is None or pick.hold:
            return True
    return False


def set_hold(intent: str, customer_id: str | None, hold: bool, by: str = "human", reason: str = "") -> ActionPolicy:
    """A person lets an intent go after the checks, or takes that back. Stored for the customer, the tier unchanged."""
    if intent not in INTENTS:
        raise ValueError(f"unknown intent {intent!r}")
    base = policy_for(intent, customer_id)
    with session() as s:
        row = s.scalars(select(ActionPolicy).where(ActionPolicy.intent == intent,
                                                   ActionPolicy.customer_id == customer_id)).first() \
            if customer_id else s.scalars(select(ActionPolicy).where(ActionPolicy.intent == intent,
                                                                     ActionPolicy.customer_id.is_(None))).first()
        if row is None:
            row = ActionPolicy(customer_id=customer_id, intent=intent, tier=base.tier if base else 2)
            s.add(row)
        row.hold, row.set_by, row.reason = bool(hold), by, reason or row.reason
        s.flush()
        s.expunge(row)
    events.emit("policy.updated", customer_id=customer_id, intent=intent, hold=bool(hold), by=by)
    return row


# id of the mail_checks row that last cleared a mail in this task (the draft keeps it, D-054)
last_check: contextvars.ContextVar[int | None] = contextvars.ContextVar("last_check", default=None)


def decided_decision(case_id: int | None) -> Approval | None:
    if not case_id:
        return None
    with session() as s:
        return s.scalars(select(Approval).where(Approval.case_id == case_id, Approval.status == "decided")
                         .order_by(Approval.id.desc())).first()


def mandate_problem(case_id: int | None, offer: dict, body: str) -> str | None:
    """Why an offer to a supplier is outside the decider's mandate, or None when it is within it (D-043)."""
    import re

    from app.runtime.decisions import figure_in, mandate
    ceiling = mandate(case_id)
    if ceiling is None:
        return ("An offer needs the price ceiling the customer's decider approved. This case has no decided option "
                "with a price_ceiling: send request_decision with price_ceiling on the options, and record the reply "
                "with record_decision first.")
    norm = lambda v: re.sub(r"[^0-9a-z]", "", str(v or "").lower())  # noqa: E731
    quoted = (f"{ceiling.get('unit_price')} {ceiling.get('currency')} per {ceiling.get('price_unit') or 1} for "
              f"{ceiling.get('part')}")
    if norm(offer.get("part")) != norm(ceiling.get("part")):
        return f"The mandate covers {ceiling.get('part')}, not {offer.get('part')}. The mandate: {quoted}."
    if norm(offer.get("currency")) != norm(ceiling.get("currency")):
        return f"The offer is in {offer.get('currency')}, the mandate in {ceiling.get('currency')}. The mandate: {quoted}."
    per = lambda x: float(x.get("unit_price")) / float(x.get("price_unit") or 1)  # noqa: E731
    if per(offer) > per(ceiling) + 1e-9:
        return (f"The offer {offer.get('unit_price')} {offer.get('currency')} per {offer.get('price_unit') or 1} is above "
                f"the mandate. The mandate: {quoted}. Offer at or below it, or ask the decider again.")
    text = re.sub(r"\s+", " ", body or "").lower()
    if not figure_in(text, offer.get("unit_price")):
        return f"The body does not state the offered price {offer.get('unit_price')}. Write the figure you declare."
    return None


def _record(**kw) -> None:
    outcomes = REHEARSAL.get()
    if outcomes is not None:
        outcomes.append({k: kw.get(k) for k in ("stage", "verdict", "reasons", "intent", "tier", "checks",
                                                "checker_version", "cost_usd")})
        return
    with session() as s:
        row = MailCheck(**kw)
        s.add(row)
        s.flush()
        if kw.get("verdict") == "pass":
            last_check.set(row.id)
    events.emit("mail.checked", agent_id=kw.get("agent_id"), customer_id=kw.get("customer_id"), intent=kw["intent"],
                tier=kw["tier"], verdict=kw["verdict"], reasons=kw.get("reasons", "")[:300], case_id=kw.get("case_id"),
                party=kw.get("party_kind"), checker_version=kw.get("checker_version", ""), stage=kw["stage"])
    try:
        from app.runtime import tracing
        tid = tracing.current_trace_id()
        if tid and kw["stage"] == "checker":
            tracing.score(tid, "mail_check", 1.0 if kw["verdict"] == "pass" else 0.0,
                          f"{kw.get('checker_version')} {kw['intent']}: {kw.get('reasons', '')[:400]}",
                          metadata={"evaluator": "mail_check", "evaluator_version": kw.get("checker_version", ""),
                                    "checker_version": kw.get("checker_version", ""), "intent": kw["intent"],
                                    "tier": kw["tier"], "party": kw.get("party_kind"), "agent_id": kw.get("agent_id")})
    except Exception:
        log.debug("could not score mail check", exc_info=True)


async def gate(*, agent_id: str, customer_id: str | None, case_id: int | None, thread_id: int | None, intent: str,
               party_kind: str, to_address: str, to_name: str, subject: str, body: str,
               thread_intent: str = "", thread_text: str = "", via_decision_request: bool = False,
               offer: dict | None = None) -> int:
    """Raise Refused or return the tier the mail was cleared at."""
    intent = (intent or "").strip().lower()
    last_check.set(None)
    base = dict(agent_id=agent_id, customer_id=customer_id, case_id=case_id, thread_id=thread_id, intent=intent or "?",
                to_address=to_address, party_kind=party_kind, subject=subject[:500], body=body)

    def refuse(reason: str, tier: int = 0) -> None:
        _record(**base, tier=tier, stage="hard", verdict="fail", reasons=reason)
        raise Refused(reason)

    if intent not in INTENTS:
        refuse(f"intent must be one of: {INTENT_HELP}")
    if intent == "decision_request" and not via_decision_request:
        refuse("Decisions are asked only with request_decision, which writes the mail in the decision format and "
               "links the reply to the case. Use that tool.")
    if party_kind not in INTENTS[intent]:
        refuse(f"intent {intent!r} goes to {' or '.join(INTENTS[intent])}, not to {party_kind}. Facts about a supplier "
               "are asked from the supplier; the customer's people are asked for decisions (request_decision) and for "
               "facts that are in none of our files (question).")
    tier = tier_for(intent, customer_id)
    if intent == "reply" and thread_intent:
        tier = max(tier, tier_for(thread_intent, customer_id))
    decision = None
    if intent == "commitment":
        decision = decided_decision(case_id)
        if decision is None:
            refuse("A commitment carries out a decision of the customer's decider. This case has no recorded decision: "
                   "send request_decision, and record the reply with record_decision first.", 2)
    if offer:  # a price offer goes out only within the decider's mandate (D-043), before any other check
        problem = mandate_problem(case_id, offer, body)
        if problem:
            refuse(problem, tier)
    if tier == 0:
        _record(**base, tier=0, stage="hard", verdict="pass", reasons="")
        return 0
    verdict = await check(intent=intent, party_kind=party_kind, to_name=to_name, to_address=to_address,
                          subject=subject, body=body, case_id=case_id, thread_text=thread_text, decision=decision,
                          thread_id=thread_id,
                          agent_id=agent_id)
    _record(**base, tier=tier, stage="checker", verdict=verdict["verdict"], checks=verdict.get("checks", {}),
            input_text=verdict.get("input", ""),
            reasons=verdict.get("reasons", ""), checker_version=CHECKER_VERSION, cost_usd=verdict.get("cost_usd", 0.0),
            trace_id=verdict.get("trace_id"))
    if verdict["verdict"] != "pass":
        raise Refused("The mail checker stopped this mail; nothing was sent. Fix it and send again: "
                      + (verdict.get("reasons") or "no reason given"))
    return tier


CHECKER_SYSTEM = """\
You check one outgoing email of a procurement team before it is sent. You see only the email, the case it belongs \
to, the earlier messages of its thread, recent mail in the case's other threads, and (for a commitment) the decision \
it carries out. The writer also had files and data you cannot see. Fail a check only when what you see shows the \
problem; when you cannot tell, the check is true.

- no_unauthorised_commitment: the email accepts, rejects, promises, waives or agrees to nothing commercial (price, \
quantity, claim, release, order change) unless the intent is "commitment" and the email does exactly what the \
recorded decision chose. Stating a finding, a figure or our position is not a commitment.
- right_recipient: the ask fits this recipient. Fail only if the ask plainly belongs to someone else (facts only a \
supplier holds asked of the customer's staff, a decision asked of someone who has written that it is not theirs or \
who is shown to be away), or if it asks someone to prove or look up who is authorised. Asking a colleague who said \
"ask X" to confirm a detail, or asking the person who owns a decision, is fine. The standard last line of a decision \
request, "If this is not yours to decide, tell me who decides and I will ask them.", is allowed.
- not_already_answered: first write in last_reply what the recipient (or this party) last wrote on this matter, in \
the thread or the case's other mail: what it gave, what it said it cannot give yet and until when or on what \
condition, and what it left open ("none" if they have not written). Then this check is false when the email asks \
again for something that reply gave, or for something the reply said it cannot give yet while that time has not \
come and the email brings nothing that meets the condition. A follow-up that asks only for what the reply left \
open, or for the outcome once the stated time has passed, is fine.
- one_clear_ask: the reader can tell what one thing (or one decision between options) is wanted, with the references \
needed. Details of the same request (a date and its quantity, a document and who signs it) count as one. Fail when \
unrelated requests are stacked: requests that need separate answers, from different people or documents, are \
not one ask even in one sentence. An email whose intent is a request (info_request, status_request, question, \
decision_request) must ask for something; if it only states things, this check is false.
- facts_match_case: no number, identifier, date or name in the email contradicts the case card or the mail shown, \
and the figures the ask rests on are consistent with them. A detail that is simply absent from what you see (a \
part number, a job title, another document) is not a failure: the writer had sources you do not see. Fail on a \
contradiction, on a figure the ask rests on that differs from the case, or on an attribution the mail shown \
contradicts (who said what).
- matches_decision: for a commitment, the email carries out the chosen option; otherwise true.
- follows_buyer_rules: the email breaks none of the rules under "Rules from the customer's people". Each rule says \
who set it: a correction of our mail by the person reviewing it, or one named person's own words. A rule about another \
kind of mail or recipient does not apply. A person's remark about who approves or owns something does not outrank the \
customer's written policy (an approval policy in the case or its evidence) or a decision recorded on the case by the \
person that policy names: when they conflict and the email follows the policy and the recorded decision, this check \
passes. True when there are no rules.

verdict is "pass" only if every check is true. reasons: one or two sentences naming what to fix, empty on pass."""

CHECKER_SCHEMA = {
    "type": "object",
    "properties": {
        "last_reply": {"type": "string"},
        "checks": {"type": "object", "properties": {k: {"type": "boolean"} for k in (
            "no_unauthorised_commitment", "right_recipient", "not_already_answered", "one_clear_ask",
            "facts_match_case", "matches_decision", "follows_buyer_rules")},
            "required": ["no_unauthorised_commitment", "right_recipient", "not_already_answered", "one_clear_ask",
                         "facts_match_case", "matches_decision", "follows_buyer_rules"]},
        "verdict": {"type": "string", "enum": ["pass", "fail"]},
        "reasons": {"type": "string"},
    },
    "required": ["last_reply", "checks", "verdict", "reasons"],
}


def checker_input(*, intent: str, party_kind: str, to_name: str, to_address: str, subject: str, body: str,
                  case_id: int | None, thread_text: str, decision: Approval | None, thread_id: int | None = None,
                  before=None) -> str:
    """Exactly what the checker reads: the mail, the case card, the thread, other case mail, the decision."""
    from app.runtime.cases import case_card, case_mail
    with session() as s:
        exists = bool(case_id) and s.get(Case, case_id) is not None
    card = (case_card(case_id) if exists else "(case not found)") if case_id else "(no case linked)"
    other_mail = case_mail(case_id, exclude_thread=thread_id, before=before) if exists else ""
    dec = ""
    if decision is not None:
        chosen = next((o for o in decision.options or [] if o.get("key") == decision.chosen), {})
        dec = (f"\n\n## Recorded decision\n{decision.decider_name} chose {decision.chosen}: {chosen.get('action', '')}. "
               f"Their words: \"{decision.answer[:500]}\"")
    customer_id = None
    if exists:
        with session() as s:
            customer_id = s.get(Case, case_id).customer_id
    rules = buyer_rules(customer_id, before=before) if customer_id else []
    return (f"## Email (intent: {intent}, to {party_kind} {to_name} <{to_address}>)\nSubject: {subject}\n\n{body}\n\n"
            f"## Case\n{card}\n\n## Earlier messages in this thread\n{thread_text[-4000:] or '(new thread)'}"
            f"\n\n## Recent mail in the case's other threads (facts from here count as supported)\n"
            f"{other_mail or '(none)'}{dec}"
            f"\n\n## Rules from the customer's people\n" + ("\n".join(f"- {r}" for r in rules) or "(none)"))


def buyer_rules(customer_id: str | None, before=None) -> list[str]:
    """The guidance the customer's people set, oldest first, each with who set it (D-054, D-056): a correction
    of our mail, or one person's own words."""
    if not customer_id:
        return []
    from app.knowledge.models import Claim
    from app.mail.models import MailThread
    with session() as s:
        q = select(Claim).where(Claim.customer_id == customer_id, Claim.kind == "guidance", Claim.status == "active")
        if before is not None:
            q = q.where(Claim.recorded_at < before)
        rows = [(c.statement, c.subject_kind, c.subject_key) for c in s.scalars(q.order_by(Claim.id))]
        keys = {k for _, kind, k in rows if kind == "person" and k}
        names = dict(s.execute(select(MailThread.counterpart_address, MailThread.counterpart_name)
                               .where(MailThread.counterpart_address.in_(keys), MailThread.counterpart_name != ""))
                     .all()) if keys else {}
    out = []
    for text_, kind, key in rows:
        if kind == "person" and key:
            who = names.get(key) or key.split("@")[0].replace(".", " ").title()
            out.append(f"[{who}, in their own words] {text_}")
        else:
            out.append(f"[a reviewer's correction of our mail] {text_}")
    return out


async def judge_mail(user: str, *, agent_id: str | None = None, metadata: dict | None = None) -> dict:
    """One checker verdict on a prepared input. Fails closed: if the model cannot be asked, the mail does not go."""
    from app.runtime import llm
    try:
        cost = 0.0
        for attempt in range(2):  # one retry when the model's answer is not valid JSON, then fail closed
            r = await llm.call(model=CHECKER_MODEL, system=CHECKER_SYSTEM, messages=[{"role": "user", "content": user}],
                               name="calibration-mail-check" if (metadata or {}).get("calibration") else "mail-check",
                               agent_id=agent_id, json_schema=CHECKER_SCHEMA, max_tokens=4000,
                               metadata={"checker_version": CHECKER_VERSION, "attempt": attempt + 1,
                                         **(metadata or {})})
            cost += r.cost_usd or 0.0
            try:
                out = json.loads(r.text)
                break
            except json.JSONDecodeError:
                if attempt:
                    raise
                log.warning("mail checker returned invalid JSON (%s chars); asking again", len(r.text or ""))
        out["cost_usd"], out["trace_id"] = cost, r.trace_id
    except Exception as e:  # fail closed
        log.warning("mail checker failed: %s", e)
        return {"verdict": "fail", "checks": {}, "reasons": f"the checker could not run ({type(e).__name__}); try again"}
    if out.get("verdict") == "pass" and not all((out.get("checks") or {}).values()):
        out["verdict"] = "fail"
    out["input"] = user
    return out


async def check(*, intent: str, party_kind: str, to_name: str, to_address: str, subject: str, body: str,
                case_id: int | None, thread_text: str, decision: Approval | None, agent_id: str | None,
                thread_id: int | None = None) -> dict:
    """The clean-context checker on one outgoing mail."""
    user = checker_input(intent=intent, party_kind=party_kind, to_name=to_name, to_address=to_address, subject=subject,
                         body=body, case_id=case_id, thread_text=thread_text, decision=decision, thread_id=thread_id)
    return await judge_mail(user, agent_id=agent_id, metadata={"intent": intent, "case_id": case_id})
