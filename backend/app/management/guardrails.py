"""Limits on what a manager may do to the organisation. Enforced in code, not in a prompt.

Each function raises `ToolError` with a message the model can act on, or returns.
"""
from datetime import timedelta

from sqlalchemy import func, select

from app.core.db import session
from app.core.models import Agent, AgentVersion, Case, now
from app.core.tools import ToolError
from app.management import mconfig

TIER_RANK = {"junior": 0, "mid": 1, "senior": 2}
MIN_REASON_CHARS = 30
OPEN_CASE_DONE = ("resolved", "dropped")


def require_reason(reason: str) -> str:
    reason = (reason or "").strip()
    if len(reason) < MIN_REASON_CHARS:
        raise ToolError("Give a reason that cites the evidence: which numbers (cost per turn, a score with its n, error "
                        "rate, cases, a message from a colleague) led you to this. One or two full sentences.")
    return reason


def check_headcount() -> None:
    cap = mconfig.max_headcount()
    with session() as s:
        n = s.scalar(select(func.count()).select_from(Agent).where(Agent.status != "fired"))
    if n >= cap:
        raise ToolError(f"Headcount cap reached: {n} of {cap} agents. Fire or repurpose someone before hiring, or "
                        "give the work to an existing colleague.")


def check_cooldown(agent_id: str) -> None:
    """A config change needs time to show its effect before the next one."""
    minutes = mconfig.cooldown_minutes()
    if minutes <= 0:
        return
    with session() as s:
        last = s.scalars(select(AgentVersion).where(AgentVersion.agent_id == agent_id)
                         .order_by(AgentVersion.version.desc()).limit(1)).first()
    if last is None:
        return
    wait = last.created_at + timedelta(minutes=minutes) - now()
    if wait > timedelta(0):
        raise ToolError(f"{agent_id} was last changed {int((now() - last.created_at).total_seconds() // 60)} min ago "
                        f"(version {last.version}: {last.reason[:120]!r}). Wait {int(wait.total_seconds() // 60) + 1} more "
                        f"minutes so the effect of that change can be measured, then compare versions. "
                        "Pausing an agent (status) is always allowed.")


def check_self_change(actor: str, agent: Agent, changes: dict) -> None:
    """Nobody raises their own tier or swaps their own model."""
    if actor != agent.id:
        return
    new_tier = changes.get("tier")
    if new_tier and TIER_RANK.get(new_tier, 0) > TIER_RANK.get(agent.tier, 0):
        raise ToolError("You cannot raise your own tier. You may lower it.")
    if "model" in changes and changes["model"] != agent.model:
        raise ToolError("You cannot change your own model override.")
    if "status" in changes:
        raise ToolError("You cannot pause or reactivate yourself.")


def check_fire(actor: str, agent: Agent) -> None:
    if agent.id == actor:
        raise ToolError("You cannot fire yourself.")
    with session() as s:
        me = s.get(Agent, actor)
        if me is not None and me.manager_id == agent.id:
            raise ToolError("You cannot fire your own manager.")
        same_role = s.scalar(select(func.count()).select_from(Agent).where(
            Agent.role == agent.role, Agent.status == "active", Agent.id != agent.id))
        open_cases = s.scalar(select(func.count()).select_from(Case).where(
            Case.owner_agent_id == agent.id, Case.status.notin_(OPEN_CASE_DONE)))
        top = s.scalar(select(func.count()).select_from(Agent).where(
            Agent.manager_id.is_(None), Agent.status == "active", Agent.id != agent.id))
    if agent.manager_id is None and not top:
        raise ToolError(f"{agent.id} is the only one at the top of the company and cannot be fired.")
    if open_cases and not same_role:
        raise ToolError(f"{agent.id} is the last {agent.role} and owns {open_cases} open cases. Hand the cases to a "
                        "colleague (update_case owner) or hire a replacement for the role first.")
