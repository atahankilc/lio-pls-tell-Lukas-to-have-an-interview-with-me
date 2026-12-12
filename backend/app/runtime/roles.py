"""Role templates, versioned in the repository (app/runtime/roles/<role>.md).

A template is a markdown file with a small front matter (title, tier, max_steps, tools,
appearance) and a prompt body with {customer_name} and {customer_id} placeholders. Nothing
customer-specific lives in a template.
"""
import json
import logging
import re
import subprocess
from pathlib import Path

from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, Customer
from app.runtime import messaging, registry
from app.runtime.registry import AgentSpec

log = logging.getLogger("runtime.roles")

ROLES = Path(__file__).parent / "roles"
ACCOUNT_LEAD = "account_lead"
FIRST_NAMES = ["Nora", "Jonas", "Ilka", "Tomas", "Selin", "Malte", "Runa", "Emil"]


def _value(raw: str):
    raw = raw.strip()
    if raw.startswith("[") and raw.endswith("]"):
        return [x.strip() for x in raw[1:-1].split(",") if x.strip()]
    if raw.startswith("{"):
        return json.loads(re.sub(r"(\w+):", r'"\1":', raw))
    return int(raw) if raw.isdigit() else raw


def load(role: str) -> tuple[dict, str]:
    text = (ROLES / f"{role}.md").read_text()
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.DOTALL)
    if not m:
        raise ValueError(f"role template {role} has no front matter")
    meta = {k.strip(): _value(v) for k, v in (line.split(":", 1) for line in m.group(1).splitlines() if ":" in line)}
    body = m.group(2).replace("\\\n", "").strip()
    return meta, body


def template_version(role: str) -> str:
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%h", "--", str(ROLES / f"{role}.md")], capture_output=True,
                             text=True, cwd=ROLES, timeout=5)
        return out.stdout.strip() or "uncommitted"
    except Exception:
        return "unknown"


def account_lead_of(customer_id: str) -> str | None:
    with session() as s:
        for a in s.scalars(select(Agent).where(Agent.role == ACCOUNT_LEAD, Agent.status == "active")):
            if (a.scope or {}).get("customer") == customer_id:
                return a.id
    return None


def ensure_account_lead(customer_id: str) -> str | None:
    """Hire the customer's account lead from the template if it has none, and give it its first task."""
    if account_lead_of(customer_id):
        return None
    with session() as s:
        c = s.get(Customer, customer_id)
        taken = set(s.scalars(select(Agent.name)))
    if c is None:
        return None
    meta, body = load(ACCOUNT_LEAD)
    name = next((n for n in FIRST_NAMES if n not in taken), f"Lead {customer_id}")
    spec = AgentSpec(name=name, title=f"{meta.get('title', 'Account Lead')}, {c.name}", role=ACCOUNT_LEAD,
                     system_prompt=body.format(customer_name=c.name, customer_id=c.id), tier=meta.get("tier", "mid"),
                     max_steps=meta.get("max_steps"), tools=list(meta.get("tools", [])),
                     scope={"customer": c.id}, appearance=meta.get("appearance", {}), id=f"lead-{c.id}")
    a = registry.hire_agent(spec, by="system", reason=f"Account lead from template {ACCOUNT_LEAD}@"
                                                      f"{template_version(ACCOUNT_LEAD)}")
    messaging.send_message("system", a.id, (
        f"You are now the account lead for {c.name}. Learn its data, open a case for each concrete problem you can "
        "prove, and move every case toward its resolution. Earlier mail threads with the customer's people and "
        "suppliers are in list_email_threads; read them before writing to anyone."), kind="task")
    log.info("hired account lead %s for %s", a.id, c.id)
    return a.id


def sync_account_leads() -> list[str]:
    """Bring existing account leads in line with the role template (prompt, tools, tier, steps): the template in the
    repository is the source of truth, so a change to it reaches the running company as a new agent version."""
    meta, body = load(ACCOUNT_LEAD)
    changed = []
    with session() as s:
        leads = [(a.id, (a.scope or {}).get("customer")) for a in s.scalars(
            select(Agent).where(Agent.role == ACCOUNT_LEAD, Agent.status == "active"))]
        names = {c.id: c.name for c in s.scalars(select(Customer))}
    for aid, cid in leads:
        if cid not in names:
            continue
        want = {"system_prompt": body.format(customer_name=names[cid], customer_id=cid), "tools": list(meta.get("tools", [])),
                "tier": meta.get("tier", "mid"), "max_steps": meta.get("max_steps")}
        try:
            registry.update_agent(aid, want, by="system", reason=f"role template {ACCOUNT_LEAD}@{template_version(ACCOUNT_LEAD)}")
            changed.append(aid)
        except ValueError:
            continue
    return changed


def sync_case_owners() -> list[str]:
    """Bring hired supplier case owners in line with their role template, as sync_account_leads does for leads."""
    meta, body = load(CASE_OWNER)
    changed = []
    with session() as s:
        owners = [(a.id, (a.scope or {}).get("customer"), (a.scope or {}).get("supplier")) for a in s.scalars(
            select(Agent).where(Agent.role == CASE_OWNER, Agent.status == "active"))]
        names = {c.id: c.name for c in s.scalars(select(Customer))}
    for aid, cid, sup in owners:
        if cid not in names or not sup:
            continue
        want = {"system_prompt": body.format(customer_name=names[cid], customer_id=cid, supplier=str(sup).upper()),
                "tools": list(meta.get("tools", [])), "tier": meta.get("tier", "mid"), "max_steps": meta.get("max_steps")}
        try:
            registry.update_agent(aid, want, by="system", reason=f"role template {CASE_OWNER}@{template_version(CASE_OWNER)}")
            changed.append(aid)
        except ValueError:
            continue
    return changed


def ensure_account_leads() -> list[str]:
    with session() as s:
        ids = list(s.scalars(select(Customer.id)))
    return [x for x in (ensure_account_lead(c) for c in ids) if x]


# --------------------------------------------------------------------------- case owners per supplier (step 5)

CASE_OWNER = "case_owner"
OVERSEER = "overseer"


def supplier_key(value) -> str | None:
    """One spelling for a supplier reference: the id as written, lower case."""
    if isinstance(value, list):
        value = value[0] if len(value) == 1 else None
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip().lower()


def owner_for_supplier(customer_id: str | None, supplier) -> str | None:
    """The active case owner of this customer and supplier, if the overseer staffed one."""
    key = supplier_key(supplier)
    if not customer_id or not key:
        return None
    with session() as s:
        for a in s.scalars(select(Agent).where(Agent.role == CASE_OWNER, Agent.status == "active")):
            sc = a.scope or {}
            if sc.get("customer") == customer_id and supplier_key(sc.get("supplier")) == key:
                return a.id
    return None
