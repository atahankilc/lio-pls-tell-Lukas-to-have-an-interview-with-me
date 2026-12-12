"""Where a case's money stands (D-060): at risk, claimed, or recovered.

Before this, "money in resolved cases" added up the amount at stake of every case that closed, so an order whose
later date was accepted, or a price claim the supplier never answered, read as money won. Now:

- at_risk: an open case's amount at stake, before we took a position;
- claimed: an open case whose claim went out (a decided request, then our notice to the supplier) and whose money
  has not come back yet;
- recovered: what the supplier's own evidence shows came back (credit note, corrected confirmation, invoice at the
  contract price), stored on the close as `closing_proof.recovered`.

A case that closes any other way (rescheduled, accepted, waived, rights reserved, no action, dropped) recovers
nothing, whatever its amount. Currencies are never added together.
"""

from __future__ import annotations

import re

from sqlalchemy import select

from app.core.db import session
from app.core.models import Approval, Case

RECOVERY_PROOFS = ("recovery", "notice_and_recovery")
TIERS = ("at_risk", "claimed", "recovered")


def claim_types(customer_id: str | None) -> set[str]:
    """Case types with a resolution that our notice starts and the supplier's evidence ends."""
    from app.runtime import cases
    return {t.key for t in cases.list_types(customer_id)
            if any(r.get("proof") == "notice_and_recovery" for r in cases.resolutions_of(t))}


def claim_notice(c: Case, types: set[str] | None = None) -> int | None:
    """For an open case: the id of our notice to the supplier sent after the decider chose to claim, else None."""
    from app.runtime import cases
    if c.stage == "closed" or c.type not in (types if types is not None else claim_types(c.customer_id)):
        return None
    with session() as s:
        d = s.scalars(select(Approval).where(Approval.case_id == c.id, Approval.status == "decided")
                      .order_by(Approval.id.desc())).first()
    if d is None or d.decided_at is None:
        return None
    chosen = next((o for o in (d.options or []) if o.get("key") == d.chosen), {})
    if cases.is_no_action(chosen):
        return None
    t = cases.get_type(c.type, c.customer_id)
    proofs = {r["code"]: r.get("proof") for r in cases.resolutions_of(t)}
    if chosen.get("resolution") and proofs.get(chosen["resolution"]) not in RECOVERY_PROOFS:
        return None  # the decider chose an outcome that brings nothing back (accept, waive, reserve rights)
    return cases._notice_after(c, d.decided_at)


def claim_answer(c: Case) -> tuple[object | None, int]:
    """Since the decider chose to claim: the supplier's latest real reply on a thread of this case (not an
    automatic reply), and how many mails we sent them. The owner reads the reply; code does not judge it."""
    from app.mail.models import MailMessage, MailThread
    with session() as s:
        d = s.scalars(select(Approval).where(Approval.case_id == c.id, Approval.status == "decided")
                      .order_by(Approval.id.desc())).first()
        if d is None or d.decided_at is None:
            return None, 0
        q = (select(MailMessage).join(MailThread, MailThread.id == MailMessage.thread_id)
             .where(MailThread.case_id == c.id, MailThread.kind == "supplier", MailMessage.at >= d.decided_at))
        mails = list(s.scalars(q.order_by(MailMessage.at)))
    theirs = [m for m in mails if m.direction == "in" and not m.auto_reply]
    return (theirs[-1] if theirs else None), sum(1 for m in mails if m.direction == "out")


def recovered_of(c: Case) -> dict | None:
    r = (c.closing_proof or {}).get("recovered") if c.stage == "closed" else None
    return r if isinstance(r, dict) and r.get("amount") else None


def tier(c: Case, types: set[str] | None = None) -> str | None:
    if c.stage == "closed":
        return "recovered" if recovered_of(c) else None
    return "claimed" if claim_notice(c, types) else "at_risk"


def ledger(cs: list[Case]) -> dict:
    """Money per tier and currency, with case counts."""
    out = {k: {} for k in TIERS}
    counts = dict.fromkeys(TIERS, 0)
    types: dict[str | None, set[str]] = {}
    for c in cs:
        if c.customer_id not in types:
            types[c.customer_id] = claim_types(c.customer_id)
        k = tier(c, types[c.customer_id])
        if k is None:
            continue
        if k == "recovered":
            r = recovered_of(c)
            amount, cur = float(r["amount"]), r.get("currency") or c.value_currency or "?"
        else:
            if not c.value_amount:
                continue
            amount, cur = float(c.value_amount), c.value_currency or "?"
        counts[k] += 1
        out[k][cur] = round(out[k].get(cur, 0.0) + amount, 2)
    return {**out, "cases": counts}


def amount_forms(amount: float) -> list[str]:
    """How an amount may be written in a mail or document: 461,792 / 461792 / 461.792,00 / 461 792.00."""
    whole = round(amount) == amount
    forms = {f"{amount:,.2f}", f"{amount:.2f}"}
    if whole:
        forms |= {f"{amount:,.0f}", f"{amount:.0f}"}
    forms |= {f.replace(",", "§").replace(".", ",").replace("§", ".") for f in list(forms)}
    forms |= {f.replace(",", " ") for f in list(forms)}
    return sorted(forms, key=len, reverse=True)


def stated_in(text: str, amount: float) -> bool:
    """True when the amount appears in the text as a number of its own (not inside a longer one)."""
    t = " ".join((text or "").split())
    return any(re.search(rf"(?<![\d.,]){re.escape(f)}(?![\d]|[.,]\d)", t) for f in amount_forms(amount))


def reopen_unrecovered(customer_id: str | None = None, *, apply: bool = False) -> list[dict]:
    """Cases closed on our notice alone under a resolution that now needs the supplier's evidence (D-060): reopen
    them as waiting on the supplier. The old close stays in the evidence trail. Dry run unless `apply`."""
    import json

    from app.core.models import now
    from app.runtime import cases
    from app.runtime.decisions import emit_case
    out = []
    with session() as s:
        q = select(Case).where(Case.stage == "closed")
        if customer_id:
            q = q.where(Case.customer_id == customer_id)
        for c in s.scalars(q.order_by(Case.id)):
            proof = c.closing_proof or {}
            if proof.get("kind") != "decision_and_notice" or proof.get("recovered"):
                continue
            t = cases.get_type(c.type, c.customer_id)
            need = {r["code"]: r.get("proof") for r in cases.resolutions_of(t)}.get(c.resolution)
            if need not in RECOVERY_PROOFS:
                continue
            notice = proof.get("notice_email_id")
            out.append({"case_id": c.id, "resolution": c.resolution, "notice_email_id": notice,
                        "value_amount": c.value_amount, "value_currency": c.value_currency})
            if not apply:
                continue
            when = c.closed_at.date().isoformat() if c.closed_at else "?"
            c.evidence = list(c.evidence or []) + [{
                "source": "reopened:D-060",
                "quote": (f"Closed as {c.resolution} on {when} on our notice alone (mail #{notice}); nothing had come "
                          f"back from the supplier. Closing summary then: {c.summary[:400]} Proof then: "
                          f"{json.dumps(proof, default=str)[:600]}")}]
            c.stage, c.resolution, c.closing_proof, c.closed_at = "awaiting", "", {}, None
            c.waiting_on = "supplier"
            c.wait_reason = "our claim went out; the supplier has not accepted, credited or corrected yet"
            c.next_action = (f"Our claim (mail #{notice}) went out and nothing has come back. Get the supplier's "
                             "acceptance, credit note or corrected confirmation; if they refuse or stay silent, ask "
                             "the decider whether to escalate, accept, or keep the claim (rights_reserved)")
            c.next_action_at, c.idle_wakes = now(), 0
            c.status = cases.derive_status(c.stage, c.waiting_on, c.resolution)
    if apply:
        for r in out:
            with session() as s:
                owner = s.get(Case, r["case_id"]).owner_agent_id
            emit_case(r["case_id"], owner)
    return out
