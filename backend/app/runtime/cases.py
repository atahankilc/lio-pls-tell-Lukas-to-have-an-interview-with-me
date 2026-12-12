"""Cases end in an outcome (D-022): the case-type registry, lifecycle rules, exit checks.

The registry is data (`case_types`, seeded from seeds/case_types.json). This module holds
only the generic rules from docs/architecture.md (Operating model); nothing here knows a
customer.
"""
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import or_, select

from app.core.db import session
from app.core.models import Approval, Case, Customer, now
from app.core.tools import ToolError
from app.runtime.models import ActionPolicy, CaseType

SEEDS = Path(__file__).parent / "seeds"

STAGES = ("detected", "evidenced", "routed", "action_out", "awaiting", "decided", "executing", "verified", "closed")
WAITING_ON = ("", "supplier", "decision", "customer", "data", "watch")  # watch: nothing to do now but see it arrive
GENERIC_RESOLUTIONS = [
    {"code": "invalid", "label": "The finding was wrong", "proof": "evidence"},
    {"code": "duplicate", "label": "Duplicate of another case", "proof": "case"},
    # D-048: the decider chose "Do nothing". A decided outcome, but no money moved and nothing was enforced.
    {"code": "no_action", "label": "The decider chose to do nothing", "proof": "decision"},
]
NO_ACTION = "no_action"


def is_no_action(option: dict) -> bool:
    """The "Do nothing" option of a decision request (older requests carry no resolution on it)."""
    return option.get("resolution") == NO_ACTION or (option.get("action") or "").strip().lower() == "do nothing"
# Our own next look at a case is never far away (D-045): a counterpart's later date is context, not a reason to sit.
MAX_WAIT = timedelta(minutes=float(os.environ.get("CASE_MAX_WAIT_MINUTES", "30")))
IDLE_PUSH = timedelta(minutes=30)
# A supplier who gave a date is not chased before it (user, D-062): their mail wakes the owner anyway, so looking
# every few minutes only spends money. Bounded so a wrong date cannot park a case for long.
SUPPLIER_DATE_MAX = timedelta(days=float(os.environ.get("CASE_SUPPLIER_DATE_MAX_DAYS", "4")))
# A wait on the customer's people is woken by their reply, by the follow-up of a question we asked, or by the date
# they gave (user, D-066); looking every few minutes in between only spends money. Bounded the same way.
CUSTOMER_WAIT_MAX = timedelta(hours=float(os.environ.get("CASE_CUSTOMER_WAIT_MAX_HOURS", "4")))
STALL_AFTER = 3


# ---------- seeding ----------

def seed_registry() -> int:
    """Upsert the portable case types when the seed file's version is newer. Returns rows written."""
    data = json.loads((SEEDS / "case_types.json").read_text())
    version = int(data.get("version", 1))
    n = 0
    with session() as s:
        for t in data["types"]:
            row = s.get(CaseType, t["key"])
            if row is not None and (row.source != "seed" or row.version >= version):
                continue
            if row is None:
                row = CaseType(key=t["key"])
                s.add(row)
            row.customer_id, row.name, row.description = None, t["name"], t.get("description", "")
            row.resolutions, row.decider_roles = t["resolutions"], t.get("decider_roles", [])
            row.closing_evidence, row.ask_supplier_for = t.get("closing_evidence", ""), t.get("ask_supplier_for", "")
            row.status, row.version, row.source = "active", version, "seed"
            n += 1
    return n


def seed_policies() -> int:
    """Default autonomy tiers per intent; existing defaults (customer_id NULL) are left as they are."""
    data = json.loads((SEEDS / "autonomy.json").read_text())
    n = 0
    with session() as s:
        have = {r.intent: r for r in s.scalars(select(ActionPolicy).where(ActionPolicy.customer_id.is_(None)))}
        for p in data["policies"]:
            row = have.get(p["intent"])
            if row is None:
                s.add(ActionPolicy(customer_id=None, intent=p["intent"], tier=int(p["tier"]),
                                   hold=bool(p.get("hold", False)), set_by="seed",
                                   reason="default from seeds/autonomy.json"))
                n += 1
            elif row.set_by == "seed" and row.hold != bool(p.get("hold", False)):  # a person's setting is kept
                row.hold = bool(p.get("hold", False))
                n += 1
    return n


# ---------- registry ----------

def list_types(customer_id: str | None) -> list[CaseType]:
    with session() as s:
        q = select(CaseType).where(or_(CaseType.customer_id.is_(None), CaseType.customer_id == customer_id))
        return list(s.scalars(q.order_by(CaseType.key)))


def get_type(key: str, customer_id: str | None) -> CaseType | None:
    with session() as s:
        t = s.get(CaseType, key)
    if t is None or (t.customer_id and t.customer_id != customer_id):
        return None
    return t


def resolutions_of(t: CaseType | None) -> list[dict]:
    return list(t.resolutions if t else []) + GENERIC_RESOLUTIONS


def type_line(t: CaseType) -> str:
    res = ", ".join(f"{r['code']} ({r['proof']})" for r in t.resolutions)
    return (f"- {t.key}{' [proposed]' if t.status == 'proposed' else ''}: {t.name}. {t.description} "
            f"Resolutions: {res}. Decides: {', '.join(t.decider_roles) or '-'}. Done when: {t.closing_evidence} "
            f"Ask the supplier for: {t.ask_supplier_for or '-'}")


# ---------- lifecycle ----------

def derive_status(stage: str, waiting_on: str, resolution: str) -> str:
    if stage == "closed":
        return "dropped" if resolution in ("invalid", "duplicate") else "resolved"
    if stage == "awaiting" or waiting_on:
        return {"supplier": "waiting_supplier", "decision": "waiting_approval",
                "customer": "waiting_customer", "data": "waiting_data", "watch": "watch"}.get(waiting_on, "open")
    return "open"


def parse_when(value: str | None) -> datetime | None:
    """ISO date or datetime; a naive value is read as UTC."""
    if not value:
        return None
    try:
        d = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as e:
        raise ToolError(f"{value!r} is not an ISO date or time (e.g. 2026-12-14T09:00:00+01:00)") from e
    if d.tzinfo is None:
        from datetime import UTC
        d = d.replace(tzinfo=UTC)
    return d


def cap_schedule(next_action_at: datetime | None, waiting_on: str | None = None,
                 wait_reason: str | None = None, case_id: int | None = None) -> tuple[datetime | None, bool]:
    """Bring a wake time to at most MAX_WAIT from now. Returns the time and whether it was moved. A case only being
    watched (the goods already left the supplier) sleeps until its own date; a case waiting on a supplier who gave a
    date (in wait_reason) sleeps until that date, at most SUPPLIER_DATE_MAX. A case waiting on the customer's people
    sleeps until the follow-up of an unanswered question of ours, or else, when they gave a date or condition, until
    then (at most CUSTOMER_WAIT_MAX). Mail about any of them still wakes the owner at once."""
    limit = now() + MAX_WAIT
    if waiting_on == "watch":
        return next_action_at, False
    if waiting_on == "supplier" and (wait_reason or "").strip():
        limit = now() + SUPPLIER_DATE_MAX
    elif waiting_on in ("customer", "decision"):
        q = question_due(case_id) if case_id else None
        if q is not None and q > now():  # a follow-up already due is the owner's call now, not a reason to wake again
            limit = q
        elif (wait_reason or "").strip():
            limit = now() + CUSTOMER_WAIT_MAX
    if next_action_at and next_action_at > limit:
        return limit, True
    return next_action_at, False


def capped_note(moved: bool) -> str:
    if not moved:
        return ""
    return (f" Your next look is capped at {int(MAX_WAIT.total_seconds() // 60)} minutes: a counterpart's later date "
            "stays as wait_reason, but on the next wake move the case another way (close it on the evidence, or ask "
            "the decider to choose between outcomes) instead of waiting for that date. Only a supplier's own date "
            "(waiting_on supplier, their words in wait_reason) lets the case sleep until then; their reply wakes you "
            "earlier.")


# ---------- exit check ----------

def _file_exists(customer_id: str, rel: str) -> bool:
    with session() as s:
        c = s.get(Customer, customer_id)
    if c is None:
        return False
    root = Path(c.workspace_path)
    if not root.is_absolute():
        from app.core.config import REPO_ROOT
        root = REPO_ROOT / root
    p = (root / rel.strip().lstrip("/")).resolve()
    return p.exists() and (root.resolve() in p.parents)


def _notice_after(case: Case, since) -> int | None:
    """Our latest mail to a supplier on a thread of this case, sent after `since` (D-039)."""
    from app.mail.models import MailMessage, MailThread
    with session() as s:
        q = (select(MailMessage.id).join(MailThread, MailThread.id == MailMessage.thread_id)
             .where(MailThread.case_id == case.id, MailThread.kind == "supplier", MailMessage.direction == "out")
             .order_by(MailMessage.id.desc()))
        if since is not None:
            q = q.where(MailMessage.at >= since)
        return s.scalar(q.limit(1))


def _mail_on_case(case: Case, email_id: int) -> bool:
    from app.mail.models import MailMessage, MailThread
    with session() as s:
        m = s.get(MailMessage, email_id)
        if m is None or m.direction != "in":
            return False
        t = s.get(MailThread, m.thread_id)
        if t is None:
            return False
        if t.case_id == case.id:
            return True
        return s.scalar(select(Approval.id).where(Approval.case_id == case.id, Approval.mail_thread_id == t.id)) is not None


def _table_exists(customer_id: str, table: str) -> bool:
    try:
        from app.workspace import files, tables
        return any(t.name == table for t in tables.list_tables(files.get_customer(customer_id)))
    except Exception:
        return False


def check_proof(case: Case, resolution: str, proof: dict) -> dict:
    """Raise ToolError unless the proof satisfies the resolution's rule. Returns the stored proof."""
    t = get_type(case.type, case.customer_id)
    res = {r["code"]: r for r in resolutions_of(t)}
    if resolution not in res:
        raise ToolError(f"{resolution!r} is not a resolution of type {case.type}. Allowed: {sorted(res)}. "
                        "Telling someone is not a resolution.")
    need = res[resolution]["proof"]
    stored: dict = {"kind": need}
    if need == "case":
        other = proof.get("duplicate_of")
        with session() as s:
            o = s.get(Case, other) if isinstance(other, int) else None
        if o is None or o.id == case.id or o.customer_id != case.customer_id:
            raise ToolError("a duplicate needs duplicate_of: the id of the other case of the same customer")
        return {"kind": "case", "duplicate_of": o.id}
    decision = None
    with session() as s:
        decision = s.scalars(select(Approval).where(Approval.case_id == case.id, Approval.status == "decided")
                             .order_by(Approval.id.desc())).first()
    ok_items = []
    bad = []
    for e in proof.get("evidence") or []:
        kind, ref = e.get("kind"), str(e.get("ref") or "")
        if kind == "file" and _file_exists(case.customer_id, ref) or kind == "mail" and ref.isdigit() and _mail_on_case(case, int(ref)) or kind == "row" and ":" in ref and _table_exists(case.customer_id, ref.split(":", 1)[0]):
            ok_items.append(e)
        else:
            bad.append(f"{kind}:{ref}")
    if need in ("recovery", "notice_and_recovery"):
        return _recovery_proof(case, resolution, need, decision, ok_items, bad, proof.get("recovered"))
    if need == "decision_and_notice":
        if decision is None:
            raise ToolError(f"{resolution!r} enforces our position and needs the decider's recorded choice first. Send "
                            "request_decision and record the reply with record_decision.")
        notice = _notice_after(case, decision.decided_at)
        if notice is None:
            raise ToolError(f"{resolution!r} needs our notice to the supplier, sent after the decision on a thread of "
                            "this case (intent 'commitment'): what we do, the amount, the clause. Send it, then close.")
        return {"kind": need, "decision_id": decision.id, "option": decision.chosen, "notice_email_id": notice,
                "evidence": ok_items}
    if need == "decision" and decision is None:
        raise ToolError(f"{resolution!r} closes by a recorded decision; this case has none. Send request_decision "
                        "and record the reply with record_decision first.")
    if resolution == NO_ACTION:
        chosen = next((o for o in (decision.options or []) if o.get("key") == decision.chosen), {})
        if not is_no_action(chosen):
            raise ToolError(f"no_action closes only when the decider chose 'Do nothing'; on request #{decision.id} they "
                            f"chose {decision.chosen}. Carry that option out and close with its resolution.")
    if need == "evidence" and not ok_items:
        raise ToolError("this resolution needs evidence that resolves to something real: kind 'file' (a workspace "
                        "path that exists), 'mail' (an inbound email id on a thread of this case) or 'row' "
                        "('table:key' of a loaded table)." + (f" Not found: {bad}" if bad else ""))
    if need == "either" and decision is None and not ok_items:
        raise ToolError("this resolution needs a recorded decision on the case or evidence that resolves (file, "
                        "inbound mail of this case, or table row)." + (f" Not found: {bad}" if bad else ""))
    stored["evidence"] = ok_items
    if decision is not None:
        stored["decision_id"] = decision.id
        stored["option"] = decision.chosen
    return stored


def _recovery_proof(case: Case, resolution: str, need: str, decision, ok_items: list[dict], bad: list[str],
                    recovered: dict | None) -> dict:
    """Money that came back (D-060): the supplier's own evidence, the amount it shows, and for a claim we made, our
    notice before it. Our notice alone recovers nothing."""
    from app.mail.models import MailMessage
    from app.runtime import money
    notice = None
    if need == "notice_and_recovery":
        if decision is None:
            raise ToolError(f"{resolution!r} needs the decider's recorded choice to claim first. Send request_decision "
                            "and record the reply with record_decision.")
        notice = _notice_after(case, decision.decided_at)
        if notice is None:
            raise ToolError(f"{resolution!r} needs our notice to the supplier, sent after the decision on a thread of "
                            "this case (intent 'commitment'): what we claim, the amount, the clause. Send it; the case "
                            "then waits for the supplier's answer.")
    with session() as s:
        sent_at = s.get(MailMessage, notice).at if notice else None
        texts, theirs = [], []
        for e in ok_items:
            if e.get("kind") == "mail":
                m = s.get(MailMessage, int(e["ref"]))
                if m.auto_reply or (sent_at is not None and m.at < sent_at):
                    continue
                theirs.append(e)
                texts.append(m.text or "")
            else:
                theirs.append(e)
                if e.get("kind") == "file":
                    texts.append(_file_text(case.customer_id, str(e["ref"])))
    if not theirs:
        raise ToolError(f"{resolution!r} closes on the supplier's own evidence that the money comes back: their mail "
                        f"on a thread of this case{' after our notice' if notice else ''} (not an automatic reply), a "
                        "credit note or corrected confirmation file, or a row of a later data sync. Until then the "
                        "case waits on the supplier: follow up. If they refuse or stay silent, ask the decider whether "
                        "to escalate, accept, or keep the claim (rights_reserved)."
                        + (f" These do not resolve to anything real: {bad}" if bad else ""))
    amount = (recovered or {}).get("amount")
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        amount = 0.0
    if amount <= 0:
        raise ToolError("give recovered_amount: the money the supplier's evidence shows coming back (credit, corrected "
                        "price times quantity, or the accepted penalty), in recovered_currency, with recovered_basis "
                        "saying how it follows from the evidence.")
    cur = ((recovered or {}).get("currency") or case.value_currency or "").strip().upper()
    if case.value_amount and (not case.value_currency or cur == case.value_currency.upper()) \
            and amount > float(case.value_amount) * 1.01:
        raise ToolError(f"recovered_amount {amount:,.2f} is more than the {case.value_amount:,.2f} at stake on this "
                        "case. Correct the amount at stake with update_case first if it was wrong.")
    stored: dict = {"kind": need, "evidence": theirs,
                    "recovered": {"amount": round(amount, 2), "currency": cur,
                                  "basis": str((recovered or {}).get("basis") or "")[:500],
                                  "stated_in_source": any(money.stated_in(t, amount) for t in texts)}}
    if decision is not None:
        stored["decision_id"], stored["option"] = decision.id, decision.chosen
    if notice:
        stored["notice_email_id"] = notice
    return stored


def _file_text(customer_id: str, rel: str) -> str:
    with session() as s:
        c = s.get(Customer, customer_id)
    if c is None:
        return ""
    root = Path(c.workspace_path)
    if not root.is_absolute():
        from app.core.config import REPO_ROOT
        root = REPO_ROOT / root
    p = (root / rel.strip().lstrip("/")).resolve()
    if root.resolve() not in p.parents:
        return ""
    try:
        return p.read_text(errors="ignore")[:200_000]
    except OSError:
        return ""


# ---------- what a turn sees ----------

def due_cases(agent_id: str, limit: int = 3) -> list[Case]:
    """Cases whose next action is due. A case with a decision request that is pending and not yet due is left
    alone: the decider's reply wakes the owner, and waking before the due time only rewrote the note (D-050). A request
    waiting in the case panel is never chased: the person's answer wakes the owner (D-054)."""
    waiting = select(Approval.id).where(Approval.case_id == Case.id, Approval.status == "pending",
                                        or_(Approval.due_at > now(), Approval.channel == "app")).exists()
    with session() as s:
        q = (select(Case).where(Case.owner_agent_id == agent_id, Case.stage != "closed", Case.next_action_at.is_not(None),
                                Case.next_action_at <= now(), ~waiting)
             .order_by(Case.deadline_at.is_(None), Case.deadline_at, Case.next_action_at).limit(limit))
        return list(s.scalars(q))


def any_due(agent_id: str) -> bool:
    return bool(due_cases(agent_id, 1))


def _when(d: datetime | None) -> str:
    return d.astimezone().strftime("%a %d %b %H:%M") if d else "-"


def case_card(case_id: int) -> str:
    """The full case at hand: what it is, how it ends, where it stands, what is pending."""
    from app.mail.models import MailThread
    with session() as s:
        c = s.get(Case, case_id)
        if c is None:
            return f"(case #{case_id} not found)"
        aps = list(s.scalars(select(Approval).where(Approval.case_id == c.id).order_by(Approval.id)))
        threads = list(s.scalars(select(MailThread).where(or_(
            MailThread.case_id == c.id, MailThread.id.in_([a.mail_thread_id for a in aps if a.mail_thread_id] or [-1])))
            .order_by(MailThread.id)))
    t = get_type(c.type, c.customer_id)
    ev = "\n".join(f"  - {e.get('source')}: {str(e.get('quote'))[:300]}" for e in (c.evidence or [])[-8:])
    lines = [
        f"### Case #{c.id} [{c.type}] stage {c.stage}{' (stalled)' if c.idle_wakes >= STALL_AFTER else ''}: {c.title}",
        f"Money at stake: {c.value_amount if c.value_amount is not None else '-'} {c.value_currency or ''}. "
        f"Deadline: {_when(c.deadline_at)}.",
        f"Summary: {c.summary}",
        f"Next action: {c.next_action or '-'} (due {_when(c.next_action_at)})"
        + (f"; waiting on {c.waiting_on}" if c.waiting_on else "") + (f" ({c.wait_reason})" if c.wait_reason else ""),
        "How this type ends: " + ("; ".join(f"{r['code']} [{r['proof']}]" for r in resolutions_of(t))) + ".",
    ]
    if t:
        lines.append(f"Done when: {t.closing_evidence} Decides (role): {', '.join(t.decider_roles) or '-'}. "
                     f"Ask the supplier for: {t.ask_supplier_for or '-'}")
    lines.append("Evidence:\n" + (ev or "  (none)"))
    for a in aps:
        opts = " ".join(f"{o.get('key')}) {o.get('action')}" for o in (a.options or []))
        lines.append(f"Decision request #{a.id} to {a.decider_name or a.approver} [{a.status}]"
                     + (f", due {_when(a.due_at)}" if a.due_at else "") + f": {a.topic or a.question[:200]}. {opts}"
                     + (f" -> chose {a.chosen}: \"{a.answer[:200]}\"" if a.chosen else "")
                     + (f" (mail thread #{a.mail_thread_id})" if a.mail_thread_id else ""))
    for a in aps:
        if a.status == "pending" and c.stage != "closed" and a.channel == "app":
            lines.append(f"Decision request #{a.id} waits for the customer's people in the case panel (not by mail). Do "
                         "not chase it, mail it or ask again; their answer wakes you. Work on what does not depend on it.")
        elif a.status == "pending" and c.stage != "closed":
            _, hint = pending_hint(a)
            if hint:
                lines.append(hint)
    last = next((a for a in reversed(aps) if a.status == "decided"), None)
    if last is not None and c.stage != "closed":
        chosen = next((o for o in (last.options or []) if o.get("key") == last.chosen), {})
        if is_no_action(chosen):
            lines.append(f"Decision request #{last.id}: the decider chose 'Do nothing'. Close the case now with "
                         "resolution no_action; no mail is needed.")
        elif not chosen.get("resolution"):
            by_proof = [r["code"] for r in resolutions_of(t) if r.get("proof") in ("evidence", "either")
                        and r not in GENERIC_RESOLUTIONS]
            lines.append(
                f"Decision request #{last.id} chose an option that names no resolution: treat what it chose as "
                "approved and carry it out; do not ask the decider again for the same thing. "
                + (f"Outcomes of this type proven by evidence ({', '.join(by_proof)}) need no new decision: get the "
                   "proof from whoever does the work and close when it arrives. " if by_proof else "")
                + "Send a new request_decision (each option naming a resolution of this type) only when the outcome "
                "itself is a choice the approved action did not make.")
    if c.stage != "closed":
        from app.runtime import money
        notice = money.claim_notice(c)
        if notice:
            reply, ours = money.claim_answer(c)
            closes = ("This case closes on the supplier's own evidence: their written acceptance, a credit note, or a "
                      "corrected confirmation or invoice at our figure, then close with recovered_amount.")
            ask = ("ask the decider now with request_decision to choose between pursuing the money (escalate to their "
                   "management, a formal dispute, or legal review; that option ends with the money coming back), "
                   "accepting, or keeping the claim (rights_reserved); do not follow up first")
            if reply is None:
                lines.append(
                    f"Our claim went out (mail #{notice}); the supplier has not answered it ({ours} mail(s) from us "
                    f"since the decision). {closes} Follow up on the thread; if they stay silent after two follow-ups, "
                    f"{ask}.")
            else:
                text = " ".join((reply.text or "").split())[:400]
                lines.append(
                    f"Our claim went out (mail #{notice}). The supplier's latest answer (mail #{reply.id}, "
                    f"{_when(reply.at)}): \"{text}\" {closes} Read their answer: if it refuses or disputes the claim "
                    f"(they hold their price, deny the clause, will not credit), {ask}. If it accepts or promises a "
                    "correction or credit, wait for that evidence until their date and close when it arrives. If it "
                    "asks for something we can give, give it.")
    recovered = (c.closing_proof or {}).get("recovered") if c.stage == "closed" else None
    if recovered:
        lines.append(f"Recovered: {recovered.get('amount')} {recovered.get('currency') or ''} "
                     f"({'stated in the source' if recovered.get('stated_in_source') else 'computed'}: "
                     f"{recovered.get('basis') or '-'})")
    asked = {a.mail_thread_id for a in aps}
    for th in threads:
        lines.append(f"Mail thread #{th.id} [{th.status}] with {th.counterpart_name or th.counterpart_address} "
                     f"({th.kind}): {th.subject}")
        if c.stage != "closed" and th.kind == "customer" and th.id not in asked and th.intent == "question":
            hint = question_hint(th)
            if hint:
                lines.append(hint)
    return "\n".join(lines)


HOME = "hq"  # where an agent sits between turns


def case_place(c: Case) -> str:
    """Where the work on a case happens, for the world: at the customer while it waits on their people, at the
    supplier when the case concerns one supplier, otherwise at our headquarters."""
    if c.waiting_on == "customer" and c.customer_id:
        return f"customer:{c.customer_id}"
    subj = c.subject if isinstance(c.subject, dict) else {}
    sups = [subj["supplier"]] if subj.get("supplier") else list(subj.get("supplier_ids") or [])
    if len(sups) == 1 and isinstance(sups[0], str) and sups[0].strip():
        return f"supplier:{sups[0].strip().lower()}"
    return HOME


def place_agent(ctx, case_id: int, closed: bool = False) -> None:
    """Show the agent where it works on a case (get_case, open_case, update_case, close_case)."""
    with session() as s:
        c = s.get(Case, case_id)
        if c is None:
            return
        place, title = case_place(c), c.title
    ctx.set_state(location=place, activity=f"{'Closed' if closed else 'On'} case #{case_id}: {title[:70]}")


QUESTION_FOLLOW_UP = timedelta(minutes=float(os.environ.get("CASE_QUESTION_FOLLOW_UP_MINUTES", "60")))


def question_due(case_id: int) -> datetime | None:
    """When the earliest unanswered mail of ours to the customer's people on this case is due a follow-up."""
    from app.mail.models import MailMessage, MailThread
    with session() as s:
        ths = list(s.scalars(select(MailThread).where(MailThread.case_id == case_id, MailThread.kind == "customer")))
        due = []
        for th in ths:
            last = s.scalars(select(MailMessage).where(MailMessage.thread_id == th.id)
                             .order_by(MailMessage.at.desc())).first()
            if last is not None and last.direction == "out":
                due.append(last.at + QUESTION_FOLLOW_UP)
    return min(due) if due else None


def question_hint(th) -> str | None:
    """A question to the customer's people that went unanswered (decision requests have pending_hint): follow up
    once, then ask someone else who would know; an automatic reply means ask someone else now."""
    from app.mail.models import MailMessage
    with session() as s:
        ms = list(s.scalars(select(MailMessage).where(MailMessage.thread_id == th.id).order_by(MailMessage.at)))
    if not ms:
        return None
    who = th.counterpart_name or th.counterpart_address
    last = ms[-1]
    if last.direction == "in":
        if last.auto_reply:
            return (f"Mail thread #{th.id}: {who} answered with an automatic reply (email #{last.id}). Ask the same "
                    "question to someone else who would know (company_people, who_decides), naming the absence.")
        return None
    waited = now() - last.at
    if waited < QUESTION_FOLLOW_UP:
        return None
    last_in = max((i for i, m in enumerate(ms) if m.direction == "in"), default=-1)
    since_answer = [m for m in ms[last_in + 1:] if m.direction == "out"]
    hours = round(waited.total_seconds() / 3600, 1)
    if len(since_answer) < 2:
        return (f"Mail thread #{th.id}: our question to {who} has been unanswered for {hours} h. Follow up once in "
                "this thread now: one short line with the question and what it holds up.")
    return (f"Mail thread #{th.id}: {who} has not answered our question or its follow-up ({hours} h). Ask someone "
            "else who would know (company_people, who_decides) in a new mail, saying it went unanswered; do not "
            "chase this thread again.")


def pending_hint(a: Approval) -> tuple[str | None, str | None]:
    """What a pending decision request needs now, read from its thread (D-050): (kind, instruction), kind one of
    away | replied | overdue | chased. (None, None) while it is simply not due."""
    from app.mail.models import MailMessage
    if not a.mail_thread_id:
        return None, None
    with session() as s:
        ms = list(s.scalars(select(MailMessage).where(MailMessage.thread_id == a.mail_thread_id,
                                                      MailMessage.at >= a.created_at).order_by(MailMessage.at)))
    replies = [m for m in ms if m.direction == "in"]
    who = a.decider_name or a.approver
    if replies and replies[-1].auto_reply:
        return "away", (f"Decision request #{a.id}: {who} answered with an automatic reply (email #{replies[-1].id}). They "
                "cannot decide now: find their deputy or manager with who_decides or company_people and send the "
                "request there (it replaces this one), stating the absence as the basis.")
    if replies:
        return "replied", (f"Decision request #{a.id}: {who} replied (email #{replies[-1].id}) and it is still open. "
                           "If the reply chooses an option of this request, record_decision now; if they named someone, "
                           "record_decision with option 'redirect'; if they asked for something, give it and send a new "
                           "request_decision with outcome options (it replaces this one).")
    if a.due_at and a.due_at <= now():
        late = round((now() - a.due_at).total_seconds() / 3600, 1)
        chased = sum(1 for m in ms if m.direction == "out") - 1
        if chased < 1:
            return "overdue", (f"Decision request #{a.id} to {who} is {late} h past due with no answer: follow up once in its "
                    f"thread now (one short line naming the choice and the cost of no answer).")
        return "chased", (f"Decision request #{a.id} to {who} is {late} h past due and was followed up: send it to their deputy "
                "or manager (who_decides) as a new request_decision, stating that it went unanswered; it replaces "
                "this one.")
    return None, None


def case_mail(case_id: int, per_thread: int = 3, max_chars: int = 9000, exclude_thread: int | None = None,
              before=None) -> str:
    """The latest messages of every mail thread linked to a case (directly or as a decision request's thread).
    `before`: only messages written before that time (to rebuild what someone saw then)."""
    from app.mail.models import MailMessage, MailThread
    with session() as s:
        linked = [a.mail_thread_id for a in s.scalars(select(Approval).where(Approval.case_id == case_id))
                  if a.mail_thread_id]
        threads = list(s.scalars(select(MailThread).where(or_(MailThread.case_id == case_id,
                                                               MailThread.id.in_(linked or [-1])))
                                 .order_by(MailThread.updated_at.desc())))
        parts = []
        for t in threads:
            if t.id == exclude_thread:
                continue
            mq = select(MailMessage).where(MailMessage.thread_id == t.id)
            if before is not None:
                mq = mq.where(MailMessage.at < before)
            msgs = list(s.scalars(mq.order_by(MailMessage.id.desc()).limit(per_thread)))
            if not msgs and before is not None:
                continue
            body = "\n".join(f"[{'we' if m.direction == 'out' else 'they'} wrote, {m.at.isoformat(timespec='minutes')}] "
                             f"{m.text[:1200]}" for m in reversed(msgs))
            parts.append(f"### Thread #{t.id} with {t.counterpart_name or t.counterpart_address} ({t.kind}): "
                         f"{t.subject}\n{body}")
    out = "\n\n".join(parts)
    return out if len(out) <= max_chars else out[:max_chars] + "\n[older mail cut]"
