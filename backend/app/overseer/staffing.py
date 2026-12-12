"""Load per owner, and case owners per customer and supplier (step 5, D-037).

The overseer reads `company_load()` and staffs with `staff_supplier()` / `release_owner()`. Hiring is
from the repository template only; the caps are the management guardrails.
"""
import os
from datetime import timedelta

from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Agent, Case, Customer, now
from app.runtime import messaging, registry, roles
from app.runtime.registry import AgentSpec

CLOSED = "closed"


def _env(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def limits() -> dict:
    return {"max_open": int(_env("OVERSEER_MAX_OPEN", 15)), "max_due_hours": _env("OVERSEER_MAX_DUE_HOURS", 2),
            "stall_hours": _env("OVERSEER_STALL_HOURS", 24), "idle_hours": _env("OVERSEER_IDLE_HOURS", 6),
            "review_hours": _env("OVERSEER_REVIEW_HOURS", 6)}


def _threads_by_case(case_ids: list[int]) -> dict[int, list]:
    from app.mail.models import MailThread
    out: dict[int, list] = {}
    with session() as s:
        for t in s.scalars(select(MailThread).where(MailThread.case_id.in_(case_ids or [-1]))):
            out.setdefault(t.case_id, []).append(t)
    return out


def supplier_of(case: Case, threads: list | None = None) -> str | None:
    """The supplier a case is about: from its subject, else the one supplier its mail threads are with."""
    subj = case.subject or {}
    for k in ("supplier", "supplier_id", "supplier_ids"):
        key = roles.supplier_key(subj.get(k))
        if key:
            return key
    parties = {t.party_key.lower() for t in threads or [] if t.kind == "supplier" and t.party_key}
    return parties.pop() if len(parties) == 1 else None


def open_cases(customer_id: str | None = None) -> list[Case]:
    with session() as s:
        q = select(Case).where(Case.stage != CLOSED)
        if customer_id:
            q = q.where(Case.customer_id == customer_id)
        return list(s.scalars(q.order_by(Case.id)))


def company_load(customer_id: str | None = None) -> dict:
    """Per owner: open, due and stalled cases, oldest due work, money; per supplier: what the account lead holds."""
    lim, t = limits(), now()
    cases = open_cases(customer_id)
    threads = _threads_by_case([c.id for c in cases])
    with session() as s:
        agents = {a.id: a for a in s.scalars(select(Agent).where(Agent.status == "active"))}
    owners: dict[str, dict] = {}
    suppliers: dict[tuple, dict] = {}
    for c in cases:
        o = owners.setdefault(c.owner_agent_id or "-", {"open": 0, "due": 0, "stalled": 0, "oldest_due_hours": 0.0,
                                                        "money": {}})
        o["open"] += 1
        if c.next_action_at and c.next_action_at <= t:
            o["due"] += 1
            o["oldest_due_hours"] = max(o["oldest_due_hours"], round((t - c.next_action_at).total_seconds() / 3600, 1))
        if c.updated_at and c.updated_at < t - timedelta(hours=lim["stall_hours"]):
            o["stalled"] += 1
        if c.value_amount and c.value_currency:
            o["money"][c.value_currency] = round(o["money"].get(c.value_currency, 0) + c.value_amount, 2)
        a = agents.get(c.owner_agent_id or "")
        if a is not None and a.role == roles.ACCOUNT_LEAD:
            sup = supplier_of(c, threads.get(c.id)) or "(no supplier)"
            row = suppliers.setdefault((c.customer_id, sup), {"customer": c.customer_id, "supplier": sup, "open": 0,
                                                              "due": 0, "money": {}})
            row["open"] += 1
            row["due"] += int(bool(c.next_action_at and c.next_action_at <= t))
            if c.value_amount and c.value_currency:
                row["money"][c.value_currency] = round(row["money"].get(c.value_currency, 0) + c.value_amount, 2)
    for aid, o in owners.items():
        a = agents.get(aid)
        o.update({"agent_id": aid, "name": a.name if a else aid, "role": a.role if a else "-",
                  "scope": (a.scope or {}) if a else {}})
        o["overloaded"] = o["open"] > lim["max_open"] or o["oldest_due_hours"] > lim["max_due_hours"]
    idle = [a.id for a in agents.values() if a.role == roles.CASE_OWNER and a.id not in owners
            and (a.updated_at or a.created_at) < t - timedelta(hours=lim["idle_hours"])]
    return {"limits": lim, "owners": sorted(owners.values(), key=lambda o: -o["open"]),
            "lead_cases_by_supplier": sorted(suppliers.values(), key=lambda r: (-r["due"], -r["open"])),
            "idle_case_owners": idle}


def reassign(customer_id: str, supplier: str, to: str, *, from_roles=(roles.ACCOUNT_LEAD,)) -> list[int]:
    """Move a supplier's open cases (and their mail threads, and threads with that supplier) to one owner."""
    from app.mail.models import MailThread
    key = roles.supplier_key(supplier)
    cases = open_cases(customer_id)
    threads = _threads_by_case([c.id for c in cases])
    with session() as s:
        from_ids = {a.id for a in s.scalars(select(Agent).where(Agent.role.in_(from_roles)))}
    moved = [c.id for c in cases if c.owner_agent_id in from_ids and c.owner_agent_id != to
             and supplier_of(c, threads.get(c.id)) == key]
    with session() as s:
        for c in s.scalars(select(Case).where(Case.id.in_(moved or [-1]))):
            c.owner_agent_id = to
        for t in s.scalars(select(MailThread).where(MailThread.customer_id == customer_id)):
            if t.case_id in moved or (t.kind == "supplier" and (t.party_key or "").lower() == key):
                t.owner_agent_id = to
    for cid in moved:
        events.emit("case.updated", agent_id=to, customer_id=customer_id, case_id=cid, owner=to, by="overseer")
    return moved


def staff_supplier(customer_id: str, supplier: str, *, by: str, reason: str, expected_effect: str) -> dict:
    """Give one supplier's cases their own owner (hired from the template if there is none), and hand them over."""
    from app.management import changes as change_log
    from app.management import guardrails
    key = roles.supplier_key(supplier)
    if not key:
        raise ValueError("name the supplier as it appears on the cases")
    with session() as s:
        c = s.get(Customer, customer_id)
        taken = set(s.scalars(select(Agent.name)))
    if c is None:
        raise ValueError(f"no customer {customer_id}")
    lead = roles.account_lead_of(customer_id)
    owner = roles.owner_for_supplier(customer_id, key)
    hired = False
    if owner is None:
        guardrails.check_headcount()
        meta, body = roles.load(roles.CASE_OWNER)
        name = next((n for n in roles.FIRST_NAMES if n not in taken), f"Owner {key}")
        spec = AgentSpec(name=name, title=f"{meta.get('title', 'Case Owner')}, {key.upper()}", role=roles.CASE_OWNER,
                         system_prompt=body.format(customer_name=c.name, customer_id=c.id, supplier=key.upper()),
                         tier=meta.get("tier", "mid"), max_steps=meta.get("max_steps"), tools=list(meta.get("tools", [])),
                         scope={"customer": c.id, "supplier": key}, appearance=meta.get("appearance", {}),
                         manager_id=lead, id=f"owner-{c.id}-{key}")
        a = registry.hire_agent(spec, by=by, reason=f"{reason} [template {roles.CASE_OWNER}@"
                                                     f"{roles.template_version(roles.CASE_OWNER)}]")
        owner, hired = a.id, True
        change_log.record(agent_id=owner, kind="hire", by=by, reason=reason, expected_effect=expected_effect,
                          to_version=1, changes={"role": [None, roles.CASE_OWNER], "scope": [None, a.scope]},
                          problem="owner_overload", expected_metric="due_backlog", expected_direction="down")
    moved = reassign(customer_id, key, owner)
    if moved:
        messaging.send_message(by, owner, (
            f"You now own {len(moved)} open case(s) of {c.name} with supplier {key.upper()}: "
            f"{', '.join('#' + str(i) for i in moved)}. Read each case and its mail threads, then move the most urgent "
            "one."), kind="task")
    if lead and moved:
        messaging.send_message(by, lead, (
            f"Cases {', '.join('#' + str(i) for i in moved)} with {key.upper()} now belong to {owner}; their mail threads "
            "went with them. Do not write to this supplier about them."), kind="chat")
    return {"owner": owner, "hired": hired, "moved": moved}


def release_owner(agent_id: str, *, by: str, reason: str) -> dict:
    """End a case owner: its open cases and threads go back to the account lead, then it is fired."""
    with session() as s:
        a = s.get(Agent, agent_id)
        if a is None or a.role != roles.CASE_OWNER:
            raise ValueError("only case owners are released this way")
        customer, supplier = (a.scope or {}).get("customer"), (a.scope or {}).get("supplier")
    lead = roles.account_lead_of(customer)
    moved = reassign(customer, supplier, lead, from_roles=(roles.CASE_OWNER,)) if lead else []
    from app.management import changes as change_log
    registry.fire_agent(agent_id, by=by, reason=reason)
    change_log.record(agent_id=agent_id, kind="fire", by=by, reason=reason, expected_effect="",
                      changes={"status": ["active", "fired"]})
    return {"released": agent_id, "returned": moved, "to": lead}
