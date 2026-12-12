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


MAIL_AUTONOMY_VALUES = ("send", "review")


def chain_above(agent_id: str) -> list[str]:
    """The agent's managers, nearest first. The mail module owns this rule when it is present."""
    try:
        from app.mail.service import chain_above as mail_chain

        return mail_chain(agent_id)
    except ImportError:
        pass
    out: list[str] = []
    with session() as s:
        a = s.get(Agent, agent_id)
        while a is not None and a.manager_id and a.manager_id not in out and a.manager_id != agent_id:
            out.append(a.manager_id)
            a = s.get(Agent, a.manager_id)
    return out


def check_mail_autonomy(actor: str, agent: Agent, changes: dict) -> None:
    """Only someone above an agent in the chain may set, change or remove its `scope.mail_autonomy`;
    nobody sets it for themselves. A scope written without the key removes the override, which is
    also a change."""
    if "scope" not in changes:
        return
    old = (agent.scope or {}).get("mail_autonomy")
    new = (changes["scope"] or {}).get("mail_autonomy")
    if old == new:
        return
    if new is not None and str(new).lower() not in MAIL_AUTONOMY_VALUES:
        raise ToolError(f'scope.mail_autonomy must be one of {MAIL_AUTONOMY_VALUES} (or left out to follow the tier).')
    if actor == agent.id:
        raise ToolError("You cannot set your own mail autonomy; whoever you report to decides that.")
    if actor not in chain_above(agent.id):
        raise ToolError(f"Only someone above {agent.id} in the reporting chain may change its mail autonomy.")


def check_mail_autonomy_on_hire(actor: str, manager_id: str | None, scope: dict) -> None:
    """A hire's mail autonomy is set by its manager or someone above that manager."""
    value = (scope or {}).get("mail_autonomy")
    if value is None:
        return
    if str(value).lower() not in MAIL_AUTONOMY_VALUES:
        raise ToolError(f'scope.mail_autonomy must be one of {MAIL_AUTONOMY_VALUES} (or left out to follow the tier).')
    if manager_id != actor and actor not in chain_above(manager_id or ""):
        raise ToolError("Only the new agent's manager, or someone above that manager, may set its mail autonomy.")


MAX_STEPS_RANGE = (8, 40)


def check_max_steps(changes: dict) -> None:
    """Steps per turn: enough to finish a piece of work, not so many that one turn burns the budget."""
    if "max_steps" not in changes or changes["max_steps"] is None:
        return
    v = changes["max_steps"]
    lo, hi = MAX_STEPS_RANGE
    if not isinstance(v, int) or isinstance(v, bool) or not lo <= v <= hi:
        raise ToolError(f"max_steps must be a whole number from {lo} to {hi}, or null for the tier default.")


def check_not_an_agent(actor: str) -> None:
    """D-033: the measures are set by people and code, never by the agents they measure (the overseer included)."""
    if actor in ("system", "human"):
        return
    raise ToolError("Evaluators, judges and their gold sets are not changed by agents (D-033): the people who are "
                    "measured must not set the measure. Read them, and tell the founder with note_founder.")


def check_tested_before_change(actor: str, agent: Agent, changes: dict, measured: tuple[str, ...],
                               hours: int = 48):
    """D-037, D-067: the overseer changes a measured field only after run_experiment tried exactly that change and its
    verdict, computed in code, was adopt. Returns that experiment record (None when no check applies)."""
    with session() as s:
        role = s.scalar(select(Agent.role).where(Agent.id == actor))
    if role != "overseer":
        return None
    wanted = {k: v for k, v in changes.items() if k in measured and v != getattr(agent, k, None)}
    if not wanted:
        return None
    from app.core.models import now as _now
    from app.management.models import ExperimentRecord
    with session() as s:
        recs = list(s.scalars(select(ExperimentRecord).where(ExperimentRecord.agent_id == agent.id,
                                                             ExperimentRecord.created_at > _now() - timedelta(hours=hours))
                              .order_by(ExperimentRecord.id.desc())))
    same = [r for r in recs if all(r.candidate.get(k) == v for k, v in wanted.items())]
    if not same:
        raise ToolError(f"Run run_experiment with exactly these changes for {agent.id} first ({sorted(wanted)}); change "
                        "only when its verdict is adopt.")
    adopted = next((r for r in same if ((r.result or {}).get("verdict") or {}).get("verdict") == "adopt"), None)
    if adopted is None:
        last = (same[0].result or {}).get("verdict") or {}
        raise ToolError(f"The experiment on exactly this change (#{same[0].id}) did not say adopt: "
                        f"{last.get('verdict', 'no verdict')}, {'; '.join(last.get('reasons', []))[:400]}. "
                        "Change only after an adopt.")
    return adopted