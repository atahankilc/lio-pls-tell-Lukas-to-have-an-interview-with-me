"""Hiring, changing and firing agents. The only place that writes the agents table.

An agent is its config row. Every change bumps `version`, stores a snapshot in
agent_versions with the reason, and emits an event. Langfuse traces carry the
version, so performance can be compared before and after a change.
"""
import re

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Agent, AgentVersion

CONFIG_FIELDS = ("name", "title", "role", "system_prompt", "tier", "model", "effort", "max_steps", "tools", "duties",
                 "scope", "manager_id", "appearance")
TIERS = ("senior", "mid", "junior")


class AgentSpec(BaseModel):
    """What it takes to hire someone."""

    name: str = Field(description="Short display name")
    title: str = Field(description="Job title")
    role: str = Field(description="Role key in snake_case, e.g. contract_analyst")
    system_prompt: str = Field(description="Who this agent is, what it owns, how it works")
    tier: str = Field(default="mid", description="senior | mid | junior")
    model: str | None = Field(default=None, description='Optional "provider:model" override of the tier')
    effort: str | None = Field(default=None, description="low | medium | high")
    max_steps: int | None = Field(default=None, description="Tool steps per turn; None means the tier default")
    tools: list[str] = Field(default_factory=list, description="Names of tools it may call")
    duties: list[dict] = Field(default_factory=list, description='Standing work: [{"instruction": str, "every_minutes": int}]')
    scope: dict = Field(default_factory=dict, description='What it is responsible for, e.g. {"customer": "acme"}')
    manager_id: str | None = None
    appearance: dict = Field(default_factory=dict, description='Look in the 3D world: {"accessory": str, "color": "#rrggbb"}')
    id: str | None = Field(default=None, description="Optional slug; generated from the role if omitted")


def snapshot(a: Agent) -> dict:
    return {f: getattr(a, f) for f in CONFIG_FIELDS} | {"status": a.status}


def public(a: Agent) -> dict:
    return {"id": a.id, "name": a.name, "title": a.title, "role": a.role, "tier": a.tier, "model": a.model,
            "effort": a.effort, "max_steps": a.max_steps, "status": a.status, "location": a.location, "activity": a.activity,
            "manager_id": a.manager_id, "scope": a.scope, "appearance": a.appearance, "version": a.version}


def _slug(s, base: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-") or "agent"
    existing = set(s.scalars(select(Agent.id).where(Agent.id.like(f"{base}%"))))
    if base not in existing:
        return base
    n = 2
    while f"{base}-{n}" in existing:
        n += 1
    return f"{base}-{n}"


def get_agent(agent_id: str) -> Agent | None:
    with session() as s:
        return s.get(Agent, agent_id)


def list_agents(include_fired: bool = False) -> list[Agent]:
    with session() as s:
        q = select(Agent).order_by(Agent.created_at)
        if not include_fired:
            q = q.where(Agent.status != "fired")
        return list(s.scalars(q))


def hire_agent(spec: AgentSpec, by: str = "system", reason: str = "") -> Agent:
    if spec.tier not in TIERS:
        raise ValueError(f"tier must be one of {TIERS}")
    with session() as s:
        agent_id = _slug(s, spec.id or spec.role.replace("_", "-"))
        a = Agent(id=agent_id, created_by=by, location="hq", **spec.model_dump(exclude={"id"}))
        s.add(a)
        s.flush()
        s.add(AgentVersion(agent_id=a.id, version=1, snapshot=snapshot(a), reason=reason or "hired", changed_by=by))
        pub = public(a)
    events.emit("agent.hired", agent_id=a.id, agent=pub, by=by, reason=reason)
    return a


def update_agent(agent_id: str, changes: dict, by: str = "system", reason: str = "") -> Agent:
    """Change config fields (see CONFIG_FIELDS) or status ("active" | "paused")."""
    bad = [k for k in changes if k not in CONFIG_FIELDS and k != "status"]
    if bad:
        raise ValueError(f"cannot change {bad}; allowed: {CONFIG_FIELDS + ('status',)}")
    if "tier" in changes and changes["tier"] not in TIERS:
        raise ValueError(f"tier must be one of {TIERS}")
    with session() as s:
        a = s.get(Agent, agent_id)
        if a is None:
            raise ValueError(f"no agent {agent_id!r}")
        diff = {k: [getattr(a, k), v] for k, v in changes.items() if getattr(a, k) != v}
        if not diff:
            return a
        for k, v in changes.items():
            setattr(a, k, v)
        a.version += 1
        s.add(AgentVersion(agent_id=a.id, version=a.version, snapshot=snapshot(a), reason=reason, changed_by=by))
        version = a.version
    # Long prompts are summarised in the event; the full text is in agent_versions.
    shown = {k: ([str(o)[:200], str(n)[:200]] if k == "system_prompt" else [o, n]) for k, (o, n) in diff.items()}
    events.emit("agent.updated", agent_id=agent_id, by=by, version=version, changes=shown, reason=reason)
    return a


def bump_version(agent_id: str, by: str = "system", reason: str = "") -> int | None:
    """A new config version without a field change: something the agent runs with changed outside its row (its
    role's playbook, D-067), so work before and after stays comparable per version."""
    with session() as s:
        a = s.get(Agent, agent_id)
        if a is None:
            return None
        a.version += 1
        s.add(AgentVersion(agent_id=a.id, version=a.version, snapshot=snapshot(a), reason=reason, changed_by=by))
        version = a.version
    events.emit("agent.updated", agent_id=agent_id, by=by, version=version, changes={}, reason=reason)
    return version


def fire_agent(agent_id: str, by: str = "system", reason: str = "") -> None:
    with session() as s:
        a = s.get(Agent, agent_id)
        if a is None or a.status == "fired":
            return
        a.status = "fired"
        a.version += 1
        s.add(AgentVersion(agent_id=a.id, version=a.version, snapshot=snapshot(a), reason=reason, changed_by=by))
    events.emit("agent.fired", agent_id=agent_id, by=by, reason=reason)
