"""Role playbooks: what a role has learned, adopted only through an experiment (D-067).

A playbook is a short list of working rules for one role ("account_lead", "case_owner"). It sits after the
role template's prompt in every agent of that role, new hires included, and lives apart from the template,
so a template sync never overwrites it. The overseer proposes a playbook as a candidate (`playbook` in
run_experiment), and adopts it with update_agent only when the experiment's verdict says so.

A rule must hold for any customer and any case: the text is refused when it names a case, an order, an
amount, an address, a supplier key, or a person, supplier, customer or agent we know by name. A finding
about one case is a case note, not a lesson for the role (D-063).
"""
from __future__ import annotations

import re

from sqlalchemy import func, select

from app.core import events
from app.core.db import session
from app.core.models import Agent, Customer
from app.management.models import RolePlaybook

MAX_CHARS = 2500
MAX_RULES = 12
HEADING = "## What this role has learned (playbook v{version})"
INTRO = ("Rules this role adopted after testing them on real work. They refine your instructions above; where they "
         "conflict with the charter or a customer's written policy, those win.")

_SPECIFIC = [
    (re.compile(r"#\s?\d+"), "a case or request number"),
    (re.compile(r"\b(case|request|approval|thread|po|order|draft)\s*(no\.?|number)?\s*\d+", re.I), "a case, order or thread number"),
    (re.compile(r"\b\d{4,}\b"), "a long number (an order, part or amount)"),
    (re.compile(r"\b\d+[.,]\d{2}\b"), "an amount"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "an email address"),
    (re.compile(r"\b[A-Z]{2,5}-\d{2,}\b"), "an identifier from the data"),
    (re.compile(r"\b(EUR|USD|CNY|€|\$)\s?\d", re.I), "an amount"),
]


def _known_names() -> set[str]:
    """Names that would make a rule about one party: people, suppliers, customers and agents we know."""
    from app.knowledge.models import Person
    from app.mail.models import MailThread
    whole: set[str] = set()  # matched as written: organisations, mailboxes, keys
    people: set[str] = set()  # also matched by first or last name
    with session() as s:
        people.update(n for (n,) in s.execute(select(Person.name)))
        people.update(n for (n,) in s.execute(select(Agent.name)))
        whole.update(n for (n,) in s.execute(select(MailThread.counterpart_name)))
        whole.update(n for (n,) in s.execute(select(Customer.name)))
        whole.update(k for (k,) in s.execute(select(Person.party_key)))
        whole.update(k for (k,) in s.execute(select(MailThread.party_key)))
    out = set()
    for n in whole | people:
        n = (n or "").strip()
        if len(n) >= 3:
            out.add(n.lower())
    for n in people:  # "Maren Vogt" also blocks "Maren" and "Vogt"
        for part in re.split(r"[\s,()/]+", (n or "").strip()):
            if len(part) >= 3 and part[0].isupper():
                out.add(part.lower())
    for n in whole:  # an organisation's distinctive first word ("Acme Corporation" blocks "Acme")
        first = re.split(r"[\s,()/]+", (n or "").strip())[0] if n else ""
        if len(first) >= 4 and first[0].isupper() and not first.isupper():
            out.add(first.lower())
    return out


def problems(text: str) -> list[str]:
    """Why this text cannot be a role's rule; empty when it can."""
    text = (text or "").strip()
    out = []
    if len(text) < 40:
        out.append("it is too short to be a working rule")
    if len(text) > MAX_CHARS:
        out.append(f"it is {len(text)} characters; keep it under {MAX_CHARS}")
    rules = [ln for ln in text.splitlines() if ln.strip().startswith(("-", "*")) or re.match(r"\s*\d+[.)]\s", ln)]
    if len(rules) > MAX_RULES:
        out.append(f"it has {len(rules)} rules; keep at most {MAX_RULES}, merge or drop the weakest")
    for rx, what in _SPECIFIC:
        m = rx.search(text)
        if m:
            out.append(f"it contains {what} ({m.group(0)!r})")
    low = text.lower()
    hit = sorted(n for n in _known_names() if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", low))
    if hit:
        out.append(f"it names a person, supplier, customer or agent ({', '.join(hit[:5])})")
    return out


def current(role: str | None) -> RolePlaybook | None:
    if not role:
        return None
    with session() as s:
        return s.scalars(select(RolePlaybook).where(RolePlaybook.role == role)
                         .order_by(RolePlaybook.version.desc()).limit(1)).first()


def text_of(role: str | None) -> str:
    p = current(role)
    return p.text if p else ""


def section(text: str, version: int | str) -> str:
    """The block that is put after the role's prompt."""
    text = (text or "").strip()
    if not text:
        return ""
    return f"{HEADING.format(version=version)}\n{INTRO}\n\n{text}"


def adopt(role: str, text: str, *, by: str, reason: str, experiment_id: int | None) -> RolePlaybook:
    """Store a new version for the role and give every active agent of the role a new config version, so its
    work before and after can be compared (compare_versions, change_history)."""
    bad = problems(text)
    if bad:
        raise ValueError("This playbook cannot be adopted: " + "; ".join(bad) + ".")
    from app.runtime import registry
    with session() as s:
        last = s.scalar(select(func.max(RolePlaybook.version)).where(RolePlaybook.role == role)) or 0
        row = RolePlaybook(role=role, version=last + 1, text=text.strip(), reason=reason, experiment_id=experiment_id,
                           created_by=by)
        s.add(row)
        s.flush()
        s.expunge(row)
    with session() as s:
        ids = list(s.scalars(select(Agent.id).where(Agent.role == role, Agent.status == "active")))
    for aid in ids:
        registry.bump_version(aid, by=by, reason=f"playbook {role} v{row.version}: {reason}")
    events.emit("playbook.adopted", agent_id=by, role=role, version=row.version, agents=ids, reason=reason[:300],
                experiment_id=experiment_id)
    return row


def history(role: str | None = None, limit: int = 10) -> list[dict]:
    with session() as s:
        q = select(RolePlaybook).order_by(RolePlaybook.id.desc()).limit(limit)
        if role:
            q = q.where(RolePlaybook.role == role)
        return [{"role": p.role, "version": p.version, "text": p.text, "reason": p.reason,
                 "experiment_id": p.experiment_id, "by": p.created_by, "at": p.created_at.isoformat()}
                for p in s.scalars(q)]
