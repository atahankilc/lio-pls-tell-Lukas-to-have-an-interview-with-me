"""Decision requests that close by mail (D-022).

A decision request is one decision, asked of one named person at the customer, in a fixed
format (bottom line first, options we can carry out, readable on a phone). The reply comes by
mail and the case owner records it with `record`; the hard checks here make sure the recorded
decision really is in that person's mail.
"""
import asyncio
import logging
import os
import re
from datetime import timedelta

from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Approval, Case, now
from app.core.tools import ToolError
from app.runtime import cases

FOLLOW_UP = min(timedelta(minutes=60), cases.MAX_WAIT)  # D-045
log = logging.getLogger("runtime.decisions")
MAX_BATCH = 5  # most decisions in one mail


def batch_window() -> timedelta | None:
    """D-038: how long a decision request waits for others to the same person (None: send at once)."""
    from app.mail import service
    try:
        minutes = float(os.environ.get("DECISION_BATCH_MINUTES", "30"))
    except ValueError:
        minutes = 30.0
    if minutes <= 0 or service.needs_approval():  # mail held for the founder goes one by one, as before
        return None
    return timedelta(minutes=minutes)


def urgent_within() -> timedelta:
    try:
        return timedelta(hours=float(os.environ.get("DECISION_URGENT_HOURS", "4")))
    except ValueError:
        return timedelta(hours=4)
# The standard last line of every decision request: the decider may redirect us. The checker knows it.
REDIRECT_LINE = "If this is not yours to decide, tell me who decides and I will ask them."
KEYS = "ABCD"


def render(*, topic: str, due, options: list[dict], recommended: str, why_now: str, after_reply: str,
           evidence: list[dict], basis: str) -> tuple[str, str]:
    """Subject and body of a decision request."""
    def bare(t: str) -> str:
        return t.strip().rstrip(".").strip()
    options = [{**o, "action": bare(o["action"]), "effect": bare(o["effect"])} for o in options]
    keys = [o["key"] for o in options]
    rec = next(o for o in options if o["key"] == recommended)
    choice = ", ".join(f'"{k}"' for k in keys[:-1]) + f' or "{keys[-1]}"'
    subject = f"DECISION by {due.astimezone().strftime('%a %d %b')}: {topic} ({'/'.join(keys)})"
    lines = [f"Recommend {rec['key']}: {rec['action']}. Reply {choice}.", "", f"Why now: {why_now}", ""]
    lines += [f"{o['key']}) {o['action']}: {o['effect']}." for o in options]
    lines += ["", f"After your reply I will: {after_reply}", "", "Evidence:"]
    lines += [f"- {e['quote']} ({e['source']})" for e in evidence]
    lines += ["", f"Why you: {bare(basis)}. {REDIRECT_LINE}"]
    return subject, "\n".join(lines)


def _owned_case(case_id: int, agent_id: str) -> Case:
    with session() as s:
        c = s.get(Case, case_id)
    if c is None:
        raise ToolError(f"no case #{case_id}")
    if c.stage == "closed":
        raise ToolError(f"case #{case_id} is closed")
    if c.owner_agent_id and c.owner_agent_id != agent_id:
        raise ToolError(f"case #{case_id} is owned by {c.owner_agent_id}; only the owner writes to a case")
    return c


async def request(*, agent_id: str, case_id: int, decider_name: str, decider_address: str, basis: str, topic: str,
                  options: list[dict], do_nothing_effect: str, recommended: str, why_now: str, after_reply: str,
                  evidence: list[dict], due_at: str) -> str:
    from app.mail import service
    c = _owned_case(case_id, agent_id)
    with session() as s:
        pending = s.scalars(select(Approval).where(Approval.case_id == case_id, Approval.status == "pending")).first()
    if pending and pending.queued_at is None and away_since(pending.decider_address or ""):
        with session() as s:  # its decider answered with an automatic reply: it can only be re-routed
            row = s.get(Approval, pending.id)
            row.status, row.answer, row.decided_at = "redirected", "decider away (automatic reply)", now()
        pending = None
    if pending and pending.queued_at is None:
        kind, _ = cases.pending_hint(pending)  # answered without a choice, or unanswered past due after a follow-up
        if kind in ("away", "replied", "chased"):
            with session() as s:
                row = s.get(Approval, pending.id)
                row.status, row.answer, row.decided_at = "redirected", "replaced by a new request (D-050)", now()
            pending = None
    if pending:
        raise ToolError(f"case #{case_id} already has a pending decision request (#{pending.id}). One at a time: wait "
                        "for the reply (it wakes you), follow up in its thread, or record a redirect.")
    if not 1 <= len(options) <= 3:
        raise ToolError("give one to three options we can carry out; 'do nothing' is added for you from do_nothing_effect")
    if not 1 <= len(evidence) <= 3:
        raise ToolError("give one to three pieces of evidence, each with its source")
    if not basis.strip():
        raise ToolError("basis is required: why this person decides (policy clause, their own statement, org chart)")
    away = away_since(decider_address)
    if away:
        raise ToolError(f"{decider_name} sent an automatic reply on {away} (out of office) and has not written since. "
                        "Do not send decisions there: ask who_decides or company_people for their deputy or manager "
                        "and address the request to that person, stating the absence as the basis.")
    due = cases.parse_when(due_at)
    if due is None or due <= now():
        raise ToolError("due_at must be a future date or time")
    ends = outcomes_of(c)
    for o in options:  # an option is an outcome the decider can choose, not a later look at the case
        if ends is not None and (o.get("resolution") or "").strip() not in ends:
            raise ToolError(
                f"option '{o['action'][:80]}' must name the resolution it ends the case with, one of "
                f"{sorted(ends)}. Waiting, collecting more evidence or reviewing again later is not an option for the "
                "decider: schedule it yourself (next_action_at), and ask for a decision once the choice is between "
                "outcomes.")
    opts = [{"key": KEYS[i], "action": o["action"].strip(), "effect": o["effect"].strip(),
             **({"resolution": o["resolution"].strip()} if o.get("resolution") else {}),
             **({"price_ceiling": o["price_ceiling"]} if o.get("price_ceiling") else {})} for i, o in enumerate(options)]
    opts.append({"key": KEYS[len(opts)], "action": "Do nothing", "effect": do_nothing_effect.strip(),
                 "resolution": cases.NO_ACTION})
    recommended = recommended.strip().upper()
    if recommended not in [o["key"] for o in opts]:
        raise ToolError(f"recommended must be one of {[o['key'] for o in opts]}")
    subject, body = render(topic=topic.strip(), due=due, options=opts, recommended=recommended, why_now=why_now.strip(),
                           after_reply=after_reply.strip(), evidence=evidence, basis=basis.strip())
    window = batch_window()
    if window is not None:
        return await _queue(agent_id=agent_id, c=c, decider_name=decider_name, decider_address=decider_address,
                            basis=basis, topic=topic, opts=opts, recommended=recommended, why_now=why_now,
                            after_reply=after_reply, evidence=evidence, due=due, subject=subject, body=body,
                            window=window)
    with session() as s:
        a = Approval(case_id=case_id, customer_id=c.customer_id, requested_by=agent_id, approver=decider_name.strip(),
                     decider_name=decider_name.strip(), decider_address=decider_address.strip().lower(),
                     basis=basis.strip(), topic=topic.strip(), question=f"{subject}\n\n{body}", options=opts,
                     recommended=recommended, why_now=why_now.strip(), after_reply=after_reply.strip(),
                     evidence=evidence, due_at=due)
        s.add(a)
        s.flush()
        aid = a.id
    try:
        res = await service.send_email(agent_id=agent_id, customer_id=c.customer_id, to=decider_address, subject=subject,
                                       body=body, to_name=decider_name, party_kind="customer",
                                       party_key=c.customer_id, case_id=case_id, intent="decision_request",
                                       via_decision_request=True)
    except Exception as e:
        with session() as s:
            s.delete(s.get(Approval, aid))
        if isinstance(e, (service.MailRefused,)):
            raise ToolError(str(e)) from e
        raise
    thread_id = None if isinstance(res, service.MailDraft) else res[0].id
    follow = min(due, now() + FOLLOW_UP)
    with session() as s:
        a = s.get(Approval, aid)
        a.mail_thread_id = thread_id
        c = s.get(Case, case_id)
        c.stage, c.waiting_on = "awaiting", "decision"
        c.next_action = f"Decision request #{aid} to {decider_name}: if no answer, follow up in its thread"
        c.next_action_at, c.wait_reason, c.idle_wakes = follow, "", 0
        c.status = cases.derive_status(c.stage, c.waiting_on, c.resolution)
    events.emit("approval.requested", agent_id=agent_id, customer_id=c.customer_id, approval_id=aid, case_id=case_id,
                approver=decider_name, question=subject, options=opts, recommended=recommended,
                due_at=due.isoformat(), thread_id=thread_id)
    emit_case(case_id, agent_id)
    if thread_id is None:
        return f"decision request #{aid} stored; the mail is held for the founder (draft #{res.id})."
    return (f"decision request #{aid} sent to {decider_name} as email thread #{thread_id}. Their reply wakes you; "
            f"case #{case_id} is awaiting the decision, follow-up due {follow.astimezone().strftime('%H:%M')}.")


async def _queue(*, agent_id, c, decider_name, decider_address, basis, topic, opts, recommended, why_now, after_reply,
                 evidence, due, subject, body, window) -> str:
    """Check the request as it would go alone, then let it wait for others to the same person (D-038)."""
    from app.mail import service
    addr = service.norm_address(decider_address)
    try:
        service.check_recipient(addr, c.customer_id)
        await service._gate(agent_id=agent_id, customer_id=c.customer_id, case_id=c.id, thread_id=None,
                            intent="decision_request", party_kind="customer", to_address=addr,
                            to_name=decider_name.strip(), subject=subject, body=body, via_decision_request=True)
    except service.MailRefused as e:
        raise ToolError(str(e)) from e
    with session() as s:
        a = Approval(case_id=c.id, customer_id=c.customer_id, requested_by=agent_id, approver=decider_name.strip(),
                     decider_name=decider_name.strip(), decider_address=addr, basis=basis.strip(), topic=topic.strip(),
                     question=f"{subject}\n\n{body}", options=opts, recommended=recommended, why_now=why_now.strip(),
                     after_reply=after_reply.strip(), evidence=evidence, due_at=due, queued_at=now())
        s.add(a)
        s.flush()
        aid = a.id
        case = s.get(Case, c.id)
        case.stage, case.waiting_on = "awaiting", "decision"
        case.next_action = f"Decision request #{aid} to {decider_name}: goes out with other decisions for them, then " \
                           "follow up in its thread if no answer"
        case.next_action_at, case.wait_reason, case.idle_wakes = now() + window + FOLLOW_UP, "", 0
        case.status = cases.derive_status(case.stage, case.waiting_on, case.resolution)
    events.emit("approval.requested", agent_id=agent_id, customer_id=c.customer_id, approval_id=aid, case_id=c.id,
                approver=decider_name, question=subject, options=opts, recommended=recommended,
                due_at=due.isoformat(), thread_id=None, queued=True)
    emit_case(c.id, agent_id)
    sent = await flush(only=(c.customer_id, addr))
    if sent:
        return f"decision request #{aid} sent to {decider_name} now (urgent or a full list); their reply wakes you."
    return (f"decision request #{aid} passed the check and waits up to {int(window.total_seconds() // 60)} minutes for "
            f"other decisions to {decider_name}; then all go out as one numbered list. You will be told the thread.")


def render_batch(items: list[Approval]) -> tuple[str, str]:
    """One mail with several decisions for one person: numbered, each with its own options."""
    due = min(a.due_at for a in items)
    topics = "; ".join(a.topic for a in items)
    subject = f"DECISIONS ({len(items)}) by {due.astimezone().strftime('%a %d %b')}: {topics}"[:300]
    example = ", ".join(f"{i} {a.recommended}" for i, a in enumerate(items, 1))
    lines = [(f"{len(items)} decisions for you, each with my recommendation. Reply with number and letter, e.g. "
              f"\"{example}\"."), ""]
    for i, a in enumerate(items, 1):
        body = a.question.split("\n\n", 1)[1] if "\n\n" in a.question else a.question
        body = body.replace(f" {REDIRECT_LINE}", "").replace(REDIRECT_LINE, "")
        lines += [f"{i}. {a.topic} (by {a.due_at.astimezone().strftime('%a %d %b %H:%M')})", body.strip(), ""]
    lines += ["If one of these is not yours to decide, tell me who decides and I will ask them."]
    return subject, "\n".join(lines)


async def flush(only: tuple[str, str] | None = None) -> list[int]:
    """Send the queued decision requests that are due: per customer and person, once the oldest has waited the
    window, or one is urgent, or the list is full. Returns the thread ids sent."""
    from app.mail import service
    window = batch_window() or timedelta(0)
    with session() as s:
        q = select(Approval).where(Approval.queued_at.is_not(None), Approval.status == "pending")
        if only:
            q = q.where(Approval.customer_id == only[0], Approval.decider_address == only[1])
        queued = list(s.scalars(q.order_by(Approval.id)))
    groups: dict[tuple, list[Approval]] = {}
    for a in queued:
        groups.setdefault((a.customer_id, a.decider_address), []).append(a)
    t, sent = now(), []
    for (customer_id, addr), items in groups.items():
        ready = (min(a.queued_at for a in items) <= t - window or len(items) >= MAX_BATCH
                 or any(a.due_at and a.due_at <= t + urgent_within() for a in items))
        if not ready:
            continue
        items = items[:MAX_BATCH]
        if len(items) == 1:
            subject, body = items[0].question.split("\n\n", 1)
        else:
            subject, body = render_batch(items)
        first = items[0]
        try:
            res = await service.send_email(agent_id=first.requested_by, customer_id=customer_id, to=addr,
                                           subject=subject, body=body, to_name=first.decider_name,
                                           party_kind="customer", party_key=customer_id,
                                           case_id=first.case_id if len(items) == 1 else None,
                                           intent="decision_request", via_decision_request=True, prechecked=True)
        except service.MailRefused as e:
            log.info("decision list to %s waits: %s", addr, e)
            continue
        thread = res[0].id
        sent.append(thread)
        follow = now() + FOLLOW_UP
        with session() as s:
            for i, a in enumerate(items, 1):
                row = s.get(Approval, a.id)
                row.mail_thread_id, row.queued_at, row.batch_item = thread, None, (i if len(items) > 1 else None)
                c = s.get(Case, a.case_id)
                if c is not None and c.stage != "closed":
                    c.next_action = f"Decision request #{a.id} to {a.decider_name} is in thread #{thread}" + (
                        f" as item {i}" if len(items) > 1 else "") + ": if no answer, follow up there"
                    c.next_action_at = min(a.due_at, follow) if a.due_at else follow
        from app.runtime import messaging
        for i, a in enumerate(items, 1):
            item = f" as item {i} of {len(items)}" if len(items) > 1 else ""
            messaging.send_message("system", a.requested_by, (
                f"Your decision request #{a.id} (case #{a.case_id}) went to {a.decider_name} in email thread #{thread}"
                f"{item}. Their reply wakes you; record only your item."), kind="chat")
            emit_case(a.case_id, a.requested_by)
    return sent


async def batch_loop() -> None:
    while True:
        try:
            await flush()
        except Exception:  # the next tick tries again
            log.warning("decision batch flush failed", exc_info=True)
        await asyncio.sleep(60)


def away_since(address: str, days: int = 21) -> str | None:
    """When the person's last mail to us was an automatic reply (out of office) within `days`: its date."""
    from app.mail.models import MailMessage
    addr = (address or "").strip().lower()
    with session() as s:
        last = s.scalars(select(MailMessage).where(MailMessage.direction == "in", MailMessage.from_address == addr,
                                                   MailMessage.at >= now() - timedelta(days=days))
                         .order_by(MailMessage.at.desc()).limit(1)).first()
    return last.at.astimezone().strftime("%a %d %b %H:%M") if last is not None and last.auto_reply else None


def link_draft_thread(case_id: int | None, thread_id: int) -> None:
    """A decision request held for the founder got its thread when the founder released it."""
    if not case_id:
        return
    with session() as s:
        a = s.scalars(select(Approval).where(Approval.case_id == case_id, Approval.status == "pending",
                                             Approval.mail_thread_id.is_(None))).first()
        if a is not None:
            a.mail_thread_id = thread_id


def _norm(t: str) -> str:
    return re.sub(r"\s+", " ", t or "").strip().lower()


def outcomes_of(c: Case) -> dict[str, str] | None:
    """The resolutions a decision option may lead to on this case, code -> proof kind (None: unknown type, no check)."""
    t = cases.get_type(c.type, c.customer_id)
    if t is None:
        return None
    return {r["code"]: r["proof"] for r in t.resolutions}


def price_figures(v) -> set[str]:
    """The ways a price can be written in a mail: 2.4, 2.40, 2,40 (D-043)."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        return set()
    out = {f"{v:g}", f"{v:.2f}", f"{v:.3f}".rstrip("0")}
    return out | {s.replace(".", ",") for s in out}


def figure_in(text: str, v) -> bool:
    """The price is written in the text as a number of its own (2.40 does not match inside 12.40)."""
    return any(re.search(rf"(?<![0-9.,]){re.escape(f)}(?![0-9])", text or "") for f in price_figures(v))


def mandate(case_id: int | None) -> dict | None:
    """The price ceiling of the decided option on a case: {part, unit_price, currency, price_unit}, or None."""
    from app.runtime.autonomy import decided_decision
    a = decided_decision(case_id)
    if a is None:
        return None
    opt = next((o for o in a.options or [] if o.get("key") == a.chosen), None)
    return (opt or {}).get("price_ceiling") or None


def record(*, agent_id: str, approval_id: int, option: str, email_id: int, quote: str,
           price_ceiling: dict | None = None) -> str:
    from app.mail.models import MailMessage
    with session() as s:
        a = s.get(Approval, approval_id)
        m = s.get(MailMessage, email_id)
    if a is None:
        raise ToolError(f"no decision request #{approval_id}")
    if a.status != "pending":
        raise ToolError(f"decision request #{approval_id} is already {a.status}")
    _owned_case(a.case_id, agent_id)
    if m is None or m.direction != "in" or m.thread_id != a.mail_thread_id:
        raise ToolError(f"email {email_id} is not a reply in the thread of decision request #{approval_id} "
                        f"(thread #{a.mail_thread_id}). Record only what the decider wrote there.")
    if not quote.strip() or _norm(quote) not in _norm(m.text):
        raise ToolError("quote must be the decider's own words, copied exactly from that email")
    option = option.strip()
    keys = [o["key"] for o in a.options or []]
    if option.lower() == "redirect":
        status, chosen = "redirected", ""
    elif option.upper() in keys:
        status, chosen = "decided", option.upper()
    else:
        raise ToolError(f"option must be one of {keys} or 'redirect'")
    if price_ceiling and status == "decided":  # the decider's own figure must be in their reply (D-043)
        figure = price_ceiling.get("unit_price")
        if not figure_in(_norm(m.text), figure):
            raise ToolError(f"price_ceiling {figure} is not in the decider's reply. Record only a figure they wrote.")
    with session() as s:
        a = s.get(Approval, approval_id)
        if price_ceiling and status == "decided":
            a.options = [{**o, "price_ceiling": price_ceiling} if o["key"] == chosen else o for o in a.options]
        a.status, a.chosen, a.answer = status, chosen, quote.strip()
        a.decided_by, a.decision_email_id, a.decided_at = m.from_address, email_id, now()
        c = s.get(Case, a.case_id)
        if status == "decided":
            act = next(o for o in a.options if o["key"] == chosen)
            c.stage, c.waiting_on = "decided", ""
            ends = f" Then close the case as {act['resolution']}." if act.get("resolution") else ""
            c.next_action = f"Carry out option {chosen} now: {act['action']} ({a.after_reply}).{ends}"
        else:
            c.stage, c.waiting_on = "routed", ""
            c.next_action = "Send the decision request to the person the decider named"
        c.next_action_at, c.wait_reason, c.idle_wakes = now(), "", 0
        c.status = cases.derive_status(c.stage, c.waiting_on, c.resolution)
        case_id, customer_id = c.id, c.customer_id
    events.emit("approval.decided", agent_id=agent_id, customer_id=customer_id, approval_id=approval_id, case_id=case_id,
                status=status, option=chosen, answer=quote.strip()[:300])
    emit_case(case_id, agent_id)
    if status == "redirected":
        return f"recorded: request #{approval_id} redirected. Send a new request_decision to the person they named."
    act = next((o for o in a.options if o["key"] == chosen), {})
    if cases.is_no_action(act):
        return (f"recorded: {a.decider_name} chose {chosen} (do nothing). Close case #{case_id} now with resolution "
                "no_action; no mail is needed.")
    if act.get("resolution"):
        return (f"recorded: {a.decider_name} chose {chosen}. Case #{case_id} is decided: carry it out now, in this "
                f"turn (for a supplier, the mail with intent commitment), then close_case with resolution "
                f"{act['resolution']} and its proof. If the proof needs the supplier's answer, close as soon as it comes.")
    return f"recorded: {a.decider_name} chose {chosen}. Case #{case_id} is decided; carry it out now."


def decide_by_human(approval_id: int, option: str | None, answer: str) -> dict:
    """The founder decides from the UI (stands in for the decider)."""
    with session() as s:
        a = s.get(Approval, approval_id)
        if a is None:
            raise ToolError("no such decision request")
        if a.status != "pending":
            raise ToolError(f"already {a.status}")
        keys = [o["key"] for o in a.options or []]
        if keys and option not in keys:
            raise ToolError(f"option must be one of {keys}")
        a.status, a.chosen, a.answer, a.decided_by, a.decided_at = "decided", option or "", answer, "human", now()
        c = s.get(Case, a.case_id) if a.case_id else None
        if c is not None and c.stage != "closed":
            act = next((o for o in a.options or [] if o["key"] == option), {"action": answer})
            c.stage, c.waiting_on, c.next_action_at, c.idle_wakes = "decided", "", now(), 0
            c.next_action = f"Carry out option {option}: {act['action']}"
            c.status = cases.derive_status(c.stage, c.waiting_on, c.resolution)
        out = {"requested_by": a.requested_by, "case_id": a.case_id, "customer_id": c.customer_id if c else None,
               "question": a.topic or a.question[:300], "option": a.chosen}
    if out["case_id"]:
        emit_case(out["case_id"], out["requested_by"])
    return out


def emit_case(case_id: int, agent_id: str | None) -> None:
    with session() as s:
        c = s.get(Case, case_id)
        if c is None:
            return
        payload = dict(case_id=c.id, status=c.status, stage=c.stage, summary=(c.summary or "")[:300],
                       next_action=c.next_action[:200], waiting_on=c.waiting_on,
                       next_action_at=c.next_action_at.isoformat() if c.next_action_at else None,
                       stalled=c.idle_wakes >= cases.STALL_AFTER, owner=c.owner_agent_id,
                       deadline_at=c.deadline_at.isoformat() if c.deadline_at else None)
        customer_id = c.customer_id
    events.emit("case.updated", agent_id=agent_id, customer_id=customer_id, **payload)
