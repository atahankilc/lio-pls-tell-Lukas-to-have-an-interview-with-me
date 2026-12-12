"""Tools for running the company: read performance, change the team, measure, experiment.

Given to the CEO, and to anyone the CEO hires for an HR or evaluation job. The tools
supply numbers and carry out decisions; which decision to take is the agent's. Limits
that must hold whatever the model thinks are in `guardrails.py`.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Agent, AgentVersion, now
from app.core.tools import ToolContext, ToolError, all_tools, tool
from app.management import changes as change_log
from app.management import evaluators as evals
from app.management import experiments, guardrails, judgements, performance, playbooks
from app.management.models import Review
from app.runtime import registry
from app.runtime.registry import AgentSpec
from app.runtime.tools_builtin import BASE_TOOLS

MANAGEMENT_TOOLS = [
    "team_performance", "agent_performance", "compare_versions", "budget_status", "list_team", "hire_agent",
    "update_agent", "fire_agent", "list_available_tools", "list_evaluators", "create_evaluator", "update_evaluator",
    "run_evaluators", "build_dataset", "run_experiment", "record_review", "change_history", "role_playbook",
]
MEASURED_FIELDS = ("system_prompt", "tier", "model", "effort", "max_steps")  # changes whose effect needs time to show


def _json(data) -> str:
    return json.dumps(data, ensure_ascii=False, default=str, separators=(",", ":"))


def _agent(agent_id: str) -> Agent:
    a = registry.get_agent(agent_id)
    if a is None:
        raise ToolError(f"No agent with id {agent_id!r}. Use list_team to see who exists.")
    return a


PREDICTION_FIELDS = ("expected_effect", "expected_metric", "expected_direction", "problem")


async def _snapshot(agent_id: str) -> dict | None:
    try:
        return await asyncio.to_thread(performance.snapshot, agent_id)
    except Exception:  # the decision still goes through; the record says the numbers were missing
        return None


def _require_prediction(args) -> str:
    expected = (args.expected_effect or "").strip()
    if len(expected) < 15:
        raise ToolError("Say what you expect this to do before you do it (expected_effect): which numbers should move, "
                        "which should stay. The prediction is checked against the measurements at the next review.")
    if args.expected_direction and args.expected_direction not in change_log.DIRECTIONS:
        raise ToolError(f"expected_direction must be one of {change_log.DIRECTIONS}")
    return expected


async def _earlier_attempts(problem: str | None, this_agent: str) -> str:
    """What was tried before against the same problem, on any agent, with how it turned out."""
    label = change_log.problem_label(problem)
    if not label:
        return ""
    past = [p for p in await asyncio.to_thread(change_log.history, None, label, 6)]
    past = past[1:]  # the newest one is the attempt just recorded
    if not past:
        return f" This is the first recorded attempt at problem {label!r}."
    return f" Earlier attempts at problem {label!r}: " + _json(past)


# --------------------------------------------------------------------------- reading


class TeamPerformanceArgs(BaseModel):
    window_hours: float = Field(default=24, gt=0, le=720, description="How far back to look")


@tool("team_performance", "The whole company in one table, most expensive agent first: turns, cost and cost per turn, "
      "tokens, latency, tool error rate, evaluation scores (mean and n), cases opened and resolved and the money in them. "
      "From Langfuse traces joined with the case log. Start a review here.", TeamPerformanceArgs)
async def team_performance(ctx: ToolContext, args: TeamPerformanceArgs) -> str:
    ctx.set_state(activity="Reading the team's numbers")
    return _json(await asyncio.to_thread(performance.team_report, args.window_hours))


class AgentPerformanceArgs(BaseModel):
    agent_id: str
    version: int | None = Field(default=None, description="A config version; then the window is that version's lifetime")
    window_hours: float = Field(default=24, gt=0, le=720, description="Used when no version is given")


@tool("agent_performance", "One agent in detail, optionally one config version of it: cost, latency, tool errors, each "
      "evaluation score with its n, cases and money at stake, recent evaluator failures with the judge's reasoning, and "
      "how the numbers moved since your last review of this agent.", AgentPerformanceArgs)
async def agent_performance(ctx: ToolContext, args: AgentPerformanceArgs) -> str:
    _agent(args.agent_id)
    ctx.set_state(activity=f"Reviewing {args.agent_id}")
    report = await asyncio.to_thread(performance.agent_report, args.agent_id, args.version, args.window_hours)
    report["recent_failures"] = _recent_failures(args.agent_id)
    report["since_last_review"] = await asyncio.to_thread(performance.since_last_review, args.agent_id)
    report["past_changes"] = await asyncio.to_thread(change_log.history, args.agent_id, None, 4)
    with session() as s:
        report["history"] = [{"version": v.version, "by": v.changed_by, "at": v.created_at.isoformat(),
                              "reason": v.reason[:300]} for v in s.scalars(
            select(AgentVersion).where(AgentVersion.agent_id == args.agent_id).order_by(AgentVersion.version.desc()).limit(6))]
    return _json(report)


def _recent_failures(agent_id: str, n: int = 5) -> list[dict]:
    from app.management.models import EvaluatorRun

    with session() as s:
        rows = s.scalars(select(EvaluatorRun).where(EvaluatorRun.agent_id == agent_id, EvaluatorRun.value < 0.5)
                         .order_by(EvaluatorRun.id.desc()).limit(n))
        return [{"evaluator": r.evaluator, "agent_version": r.agent_version, "value": r.value, "why": r.comment[:400],
                 "turn": r.subject_key} for r in rows]


class CompareVersionsArgs(BaseModel):
    agent_id: str
    v1: int = Field(description="The earlier config version")
    v2: int = Field(description="The later config version")


@tool("compare_versions", "Before and after a config change of one agent: what changed and why, and each version's cost "
      "per turn, latency, error rate, scores and cases, with sample sizes and caveats. Use it to check whether a change "
      "you made worked.", CompareVersionsArgs)
async def compare_versions(ctx: ToolContext, args: CompareVersionsArgs) -> str:
    _agent(args.agent_id)
    return _json(await asyncio.to_thread(performance.compare_versions, args.agent_id, args.v1, args.v2))


class NoArgs(BaseModel):
    pass


@tool("budget_status", "Money spent on models per provider against the company's limits, and which models it went to.",
      NoArgs)
async def budget_status(ctx: ToolContext, args: NoArgs) -> str:
    return _json(await asyncio.to_thread(performance.budget))


@tool("list_team", "Everyone in the company with their full config: role, tier, tools, duties, scope, manager, status "
      "and config version. Fired agents are left out.", NoArgs)
async def list_team(ctx: ToolContext, args: NoArgs) -> str:
    from app.management import mconfig

    team = [{"id": a.id, "name": a.name, "title": a.title, "role": a.role, "tier": a.tier, "model": a.model,
             "effort": a.effort, "status": a.status, "version": a.version, "manager_id": a.manager_id, "scope": a.scope,
             "tools": a.tools, "duties": a.duties, "hired_by": a.created_by, "hired_at": a.created_at.isoformat(),
             "system_prompt_chars": len(a.system_prompt)} for a in registry.list_agents()]
    return _json({"headcount": len(team), "headcount_cap": mconfig.max_headcount(), "team": team})


@tool("list_available_tools", "Every tool that exists in the company and can be given to an agent, with what it does. "
      "Base tools are given to everyone automatically; list the others in a hire's `tools`.", NoArgs)
async def list_available_tools(ctx: ToolContext, args: NoArgs) -> str:
    out = []
    for name, spec in sorted(all_tools().items()):
        out.append({"name": name, "does": spec.description[:260], "area": spec.module.split(".")[1] if "." in spec.module else spec.module,
                    "everyone_has_it": name in BASE_TOOLS, "changes_things": spec.mutating})
    return _json(out)


# --------------------------------------------------------------------------- changing the team


class HireArgs(AgentSpec):
    reason: str = Field(description="Why the company needs this hire now, citing the evidence (a gap, a workload, a "
                                    "colleague's request, numbers)")
    expected_effect: str = Field(description="Your prediction, made now, before it is tried: what will change and what "
                                             'will stay the same, e.g. "cost per turn down by about half, finding_supported '
                                             'unchanged". It is checked against the measurements later.')
    expected_metric: str | None = Field(default=None, description="The one metric that decides whether this worked: "
                                        "cost_per_turn_usd, latency_avg_s, tool_error_rate, draft_approval_rate, or a score name")
    expected_direction: str | None = Field(default=None, description="Where you expect that metric to go: up | down | same")
    problem: str | None = Field(default=None, description="Short snake_case label of the recurring problem this addresses, "
                                "e.g. unsupported_findings. Reuse a label from change_history when it is the same problem.")


@tool("hire_agent", "Hire a new agent. You write the whole spec: who it is and how it works (system_prompt), its tier, "
      "the tools it gets (see list_available_tools), standing duties, scope and look. It starts at headquarters and "
      "acts when it gets a message or a duty is due, so send it its first task afterwards.", HireArgs, mutating=True)
async def hire_agent(ctx: ToolContext, args: HireArgs) -> str:
    reason = guardrails.require_reason(args.reason)
    expected = _require_prediction(args)
    guardrails.check_headcount()
    if len(args.system_prompt.strip()) < 80:
        raise ToolError("The system prompt is the hire's whole understanding of its job. Write who it is, what it owns, "
                        "how it works and what good looks like.")
    spec = AgentSpec(**args.model_dump(exclude={"reason", *PREDICTION_FIELDS}))
    if spec.manager_id is None:
        spec.manager_id = ctx.agent_id
    guardrails.check_mail_autonomy_on_hire(ctx.agent_id, spec.manager_id, spec.scope)
    known = all_tools()
    unknown = [t for t in spec.tools if t not in known]
    try:
        a = registry.hire_agent(spec, by=ctx.agent_id, reason=reason)
    except ValueError as e:
        raise ToolError(str(e)) from e
    note = f" Note: these tools do not exist (yet) and will be ignored: {unknown}." if unknown else ""
    change_log.record(agent_id=a.id, kind="hire", by=ctx.agent_id, reason=reason, expected_effect=expected, to_version=1,
                      changes={"role": [None, a.role], "tier": [None, a.tier]}, problem=args.problem,
                      expected_metric=args.expected_metric, expected_direction=args.expected_direction)
    note += await _earlier_attempts(args.problem, a.id)
    return f"Hired {a.name} as {a.title}: id {a.id}, tier {a.tier}, version 1.{note} Send {a.id} a task to get it started."


class UpdateAgentArgs(BaseModel):
    agent_id: str
    changes: dict = Field(description='Fields to change, e.g. {"tier": "junior"} or {"playbook": "<the role\'s full new '
                                      'playbook>"}. A playbook applies to every agent of this agent\'s role and goes '
                                      "alone, without other fields. "
                                      "Allowed: name, title, role, system_prompt, playbook, tier, model, effort, tools, duties, scope, "
                                      'manager_id, appearance, max_steps (steps per turn, 8 to 40; null = the tier '
                                      'default), status ("active" | "paused")')
    reason: str = Field(description="Why, citing the numbers that led to it")
    expected_effect: str = Field(description="Your prediction, made now, before it is tried: what will change and what "
                                             'will stay the same, e.g. "cost per turn down by about half, finding_supported '
                                             'unchanged". It is checked against the measurements later.')
    expected_metric: str | None = Field(default=None, description="The one metric that decides whether this worked: "
                                        "cost_per_turn_usd, latency_avg_s, tool_error_rate, draft_approval_rate, or a score name")
    expected_direction: str | None = Field(default=None, description="Where you expect that metric to go: up | down | same")
    problem: str | None = Field(default=None, description="Short snake_case label of the recurring problem this addresses, "
                                "e.g. unsupported_findings. Reuse a label from change_history when it is the same problem.")


@tool("update_agent", "Change an agent's config: demote or promote its tier, rewrite its system prompt, change its "
      "tools, duties or scope, pause it. Creates a new config version, so its performance before and after can be "
      "compared (compare_versions). The numbers at the moment of the decision are stored with your reason.",
      UpdateAgentArgs, mutating=True)
async def update_agent(ctx: ToolContext, args: UpdateAgentArgs) -> str:
    reason = guardrails.require_reason(args.reason)
    expected = _require_prediction(args)
    a = _agent(args.agent_id)
    if a.status == "fired":
        raise ToolError(f"{a.id} was fired; hire a new agent instead.")
    if not args.changes:
        raise ToolError("No changes given.")
    if "playbook" in args.changes:
        return await _adopt_playbook(ctx, a, args, reason, expected)
    guardrails.check_self_change(ctx.agent_id, a, args.changes)
    guardrails.check_mail_autonomy(ctx.agent_id, a, args.changes)
    if any(k in args.changes and args.changes[k] != getattr(a, k) for k in MEASURED_FIELDS):
        guardrails.check_cooldown(a.id)
    if "status" in args.changes and args.changes["status"] not in ("active", "paused"):
        raise ToolError('status can be "active" or "paused"; use fire_agent to fire.')
    guardrails.check_max_steps(args.changes)
    guardrails.check_tested_before_change(ctx.agent_id, a, args.changes, MEASURED_FIELDS)
    before = a.version
    described = change_log.describe_changes(a, args.changes)
    snap = await _snapshot(a.id)
    measured = performance.snapshot_line(snap) if snap else "metrics unavailable"
    try:
        updated = registry.update_agent(a.id, args.changes, by=ctx.agent_id,
                                        reason=f"{reason} [measured at decision: {measured}]")
    except ValueError as e:
        raise ToolError(str(e)) from e
    if updated.version == before:
        return f"Nothing changed: {a.id} already has these values."
    change_log.record(agent_id=a.id, kind="update", by=ctx.agent_id, reason=reason, expected_effect=expected,
                      from_version=before, to_version=updated.version, changes=described, problem=args.problem,
                      expected_metric=args.expected_metric, expected_direction=args.expected_direction,
                      measured_before=snap or {})
    return (f"{a.id} is now version {updated.version} ({', '.join(sorted(args.changes))} changed). Before: {measured}. "
            f"Your prediction is recorded: {expected!r}. Check it later with agent_performance({a.id}) or "
            f"compare_versions({a.id}, {before}, {updated.version})." + await _earlier_attempts(args.problem, a.id))


async def _adopt_playbook(ctx: ToolContext, a: Agent, args: "UpdateAgentArgs", reason: str, expected: str) -> str:
    """A new playbook for the agent's role (D-067), only after an experiment on exactly this text said adopt."""
    if len(args.changes) > 1:
        raise ToolError("Change the playbook alone; other fields go in a separate update_agent.")
    text = str(args.changes["playbook"] or "").strip()
    with session() as s:
        actor_role = s.scalar(select(Agent.role).where(Agent.id == ctx.agent_id))
    if actor_role == a.role:
        raise ToolError("Nobody changes the playbook of their own role.")
    if text == playbooks.text_of(a.role):
        return f"Nothing changed: the {a.role} playbook already reads like this."
    record = guardrails.check_tested_before_change(ctx.agent_id, a, {"playbook": text}, ("playbook",))
    before = a.version
    snap = await _snapshot(a.id)
    old = playbooks.current(a.role)
    try:
        row = await asyncio.to_thread(playbooks.adopt, a.role, text, by=ctx.agent_id, reason=reason,
                                      experiment_id=record.id if record else None)
    except ValueError as e:
        raise ToolError(str(e)) from e
    after = _agent(a.id).version
    change_log.record(agent_id=a.id, kind="playbook", by=ctx.agent_id, reason=reason, expected_effect=expected,
                      from_version=before, to_version=after,
                      changes={"playbook": [f"{a.role} v{old.version}" if old else None, f"{a.role} v{row.version}"]},
                      problem=args.problem, expected_metric=args.expected_metric,
                      expected_direction=args.expected_direction, measured_before=snap or {})
    return (f"The {a.role} playbook is now version {row.version}; every active {a.role} runs with it from its next turn "
            f"and new hires get it. {a.id} is now version {after}. Your prediction is recorded: {expected!r}. Check it "
            f"later with compare_versions({a.id}, {before}, {after}).")


class RolePlaybookArgs(BaseModel):
    role: str = Field(description="The role, e.g. case_owner or account_lead")


@tool("role_playbook", "The rules a role has learned so far (its playbook) and the earlier versions with why each was "
      "adopted. Read it before you write a candidate playbook: the candidate replaces the whole text.", RolePlaybookArgs)
async def role_playbook(ctx: ToolContext, args: RolePlaybookArgs) -> str:
    rows = await asyncio.to_thread(playbooks.history, args.role, 5)
    if not rows:
        return _json({"role": args.role, "current": None, "note": "This role has no playbook yet."})
    return _json({"role": args.role, "current": rows[0], "earlier": rows[1:]})


class FireAgentArgs(BaseModel):
    agent_id: str
    reason: str = Field(description="Why, citing the numbers or events that led to it")


@tool("fire_agent", "Fire an agent for good. Its memory stays in the record but it stops working. Hand over its open "
      "cases first.", FireAgentArgs, mutating=True)
async def fire_agent(ctx: ToolContext, args: FireAgentArgs) -> str:
    reason = guardrails.require_reason(args.reason)
    a = _agent(args.agent_id)
    if a.status == "fired":
        return f"{a.id} was already fired."
    guardrails.check_fire(ctx.agent_id, a)
    snap = await _snapshot(a.id)
    measured = performance.snapshot_line(snap) if snap else "metrics unavailable"
    registry.fire_agent(a.id, by=ctx.agent_id, reason=f"{reason} [measured at decision: {measured}]")
    change_log.record(agent_id=a.id, kind="fire", by=ctx.agent_id, reason=reason, expected_effect="", from_version=a.version,
                      changes={"status": [a.status, "fired"]}, measured_before=snap or {})
    return f"{a.id} ({a.title}) has been fired. Last numbers: {measured}."


# --------------------------------------------------------------------------- evaluators


class ListEvaluatorsArgs(BaseModel):
    include_inactive: bool = True


@tool("list_evaluators", "The evaluators that score the agents' work: what each measures, how (code check or LLM judge "
      "with its rubric), whom it targets, and its recent mean and n. Read this before deciding the metrics are wrong.",
      ListEvaluatorsArgs)
async def list_evaluators(ctx: ToolContext, args: ListEvaluatorsArgs) -> str:
    recent = evals.stats()
    rows = [evals.evaluator_dict(e) | {"recent": recent.get(e.name)} for e in evals.list_evaluators(not args.include_inactive)]
    return _json({"evaluators": rows, "code_checks_available": sorted(evals.CODE_CHECKS)})


class CreateEvaluatorArgs(BaseModel):
    name: str = Field(description="snake_case name of what is measured (it becomes the score name), e.g. deadline_stated")
    kind: str = Field(default="judge", description='"judge" (an LLM applies your rubric) or "code" (a built-in check)')
    description: str = Field(description="One sentence: what a good result looks like")
    applies_to: str = Field(default="turn", description='What it reads: "turn" (the whole turn: task, actions, closing '
                                                        'note), "case" (cases written in the turn, with evidence) or '
                                                        '"email" (emails written in the turn)')
    prompt: str = Field(default="", description="For a judge: the rubric. Say exactly what passes and what fails.")
    check_name: str | None = Field(default=None, description="For a code evaluator: one of the built-in checks")
    target_role: str | None = Field(default=None, description="Only score agents with this role")
    target_agent: str | None = Field(default=None, description="Only score this agent")
    tier: str = Field(default="junior", description="Model tier of the judge; junior unless the rubric needs more")


@tool("create_evaluator", "Add a new way of measuring work, when the current scores do not capture what matters. A "
      "judge is an LLM that reads your rubric and the relevant part of each turn and answers pass or fail with its "
      "reasoning. It scores new turns from now on; run_evaluators applies it immediately.", CreateEvaluatorArgs,
      mutating=True)
async def create_evaluator(ctx: ToolContext, args: CreateEvaluatorArgs) -> str:
    guardrails.check_not_an_agent(ctx.agent_id)
    try:
        e = evals.create_evaluator(**args.model_dump(), by=ctx.agent_id)
    except ValueError as err:
        raise ToolError(str(err)) from err
    return f"Evaluator {e.name} ({e.kind}, reads {e.applies_to}) is active. Run run_evaluators to score recent turns with it."


class UpdateEvaluatorArgs(BaseModel):
    name: str
    changes: dict = Field(description="Any of: description, prompt, active (bool), target_role, target_agent, tier, "
                                      "applies_to, check_name")


@tool("update_evaluator", "Fix or retire an evaluator: rewrite a judge's rubric when it misjudges, narrow whom it "
      "targets, or set active false. A changed rubric scores turns again under a new evaluator version.",
      UpdateEvaluatorArgs, mutating=True)
async def update_evaluator(ctx: ToolContext, args: UpdateEvaluatorArgs) -> str:
    guardrails.check_not_an_agent(ctx.agent_id)
    try:
        e = evals.update_evaluator(args.name, args.changes, by=ctx.agent_id)
    except ValueError as err:
        raise ToolError(str(err)) from err
    return f"Evaluator {e.name} updated: version {e.version}, {'active' if e.active else 'inactive'}."


class RunEvaluatorsArgs(BaseModel):
    agent_id: str | None = Field(default=None, description="Only this agent's turns; omit for everyone")
    limit: int = Field(default=15, ge=1, le=50, description="Most turns to score in this run (judges cost money)")
    since_hours: float = Field(default=24, gt=0, le=240)
    names: list[str] | None = Field(default=None, description="Only these evaluators")


@tool("run_evaluators", "Score recent turns that have not been scored yet with the active evaluators, and write the "
      "scores to Langfuse. Runs on a schedule anyway; call it when you need fresh numbers now or after adding an "
      "evaluator. Returns means per evaluator and agent, and the failures with reasons.", RunEvaluatorsArgs, mutating=True)
async def run_evaluators(ctx: ToolContext, args: RunEvaluatorsArgs) -> str:
    guardrails.check_not_an_agent(ctx.agent_id)
    ctx.set_state(activity="Scoring recent work")
    return _json(await evals.run_evaluators(args.agent_id, limit=args.limit, since_hours=args.since_hours,
                                            names=args.names, by=ctx.agent_id))


# --------------------------------------------------------------------------- experiments


class BuildDatasetArgs(BaseModel):
    agent_id: str
    limit: int = Field(default=20, ge=1, le=100)
    since_hours: float = Field(default=72, gt=0, le=720)


@tool("build_dataset", "Turn an agent's recent real turns into its test dataset in Langfuse: failures first, then "
      "samples. Experiments replay this dataset. Failures found by evaluators are added automatically as they happen.",
      BuildDatasetArgs, mutating=True)
async def build_dataset(ctx: ToolContext, args: BuildDatasetArgs) -> str:
    _agent(args.agent_id)
    return _json(await asyncio.to_thread(experiments.build_dataset, args.agent_id, args.limit, args.since_hours))


class RunExperimentArgs(BaseModel):
    agent_id: str
    candidate_changes: dict = Field(description='The config to try, e.g. {"tier": "junior"} or {"playbook": "<the '
                                                'role\'s whole playbook as it would read>"}. Allowed: playbook, tier, model, '
                                                "effort, tools, scope, system_prompt. Prefer playbook over system_prompt: "
                                                "the prompt is re-synced from the role template on restart.")
    dataset: str | None = Field(default=None, description="Langfuse dataset name; default is the agent's own")
    limit: int = Field(default=10, ge=1, le=25, description="Items to replay. Each is replayed twice (live and candidate)")
    include_baseline: bool = Field(default=True, description="Also replay with the live config, for a fair comparison")
    split: str = Field(default="all", description='Which items: "all", or one of two fixed halves, "dev" and "holdout". '
                                                  "When you write a playbook after looking at failures, tune it on dev and "
                                                  "confirm it once on holdout, which the tuning never saw.")
    source: Literal["open_cases", "past_turns"] = Field(
        default="open_cases", description="open_cases: the agent takes the next step on each of its open cases now, "
        "once per arm from the same state, with mail rehearsed through the real checks (default). past_turns: replay "
        "old inputs (the world has moved on since; mostly writes nothing).")
    target_metric: str | None = Field(
        default=None, description="The one metric this change should improve, e.g. mail_gate_pass or a code check. "
        "Not needed for a tier, model or effort change, which is tested for cost at equal quality. Required for a "
        "playbook or prompt change, else the verdict stays inconclusive.")


@tool("run_experiment", "Try a config change before making it: the agent works its open cases (or replays past inputs) "
      "once with its live config and once with your candidate, without touching the live agent or the outside world. "
      "Both are scored with the same evaluators; mail is rehearsed through the production checks without sending. "
      "The result carries a verdict computed in code (adopt, reject, inconclusive, confirm_on_holdout) with the "
      "reasons; update_agent accepts the change only after an adopt. Costs model calls for every item, twice.",
      RunExperimentArgs, mutating=True)
async def run_experiment(ctx: ToolContext, args: RunExperimentArgs) -> str:
    _agent(args.agent_id)
    ctx.set_state(activity=f"Testing a config change for {args.agent_id}")
    try:
        result = await experiments.run_experiment(args.agent_id, args.candidate_changes, args.dataset, limit=args.limit,
                                                  include_baseline=args.include_baseline, by=ctx.agent_id,
                                                  split=args.split, source=args.source,
                                                  target_metric=args.target_metric)
    except ValueError as e:
        raise ToolError(str(e)) from e
    return _json(result)


# --------------------------------------------------------------------------- reviews


class RecordReviewArgs(BaseModel):
    subject_agent: str
    verdict: str = Field(description="Your assessment in a sentence or two")
    metrics: dict = Field(description="The numbers you based it on, e.g. {\"cost_per_turn_usd\": 0.21, "
                                      "\"evidence_cited\": {\"mean\": 0.9, \"n\": 12}}")
    decision: str = Field(description='What you decided and did, or "no change" and why')
    rating: Literal["good", "mixed", "poor"] = Field(description="Your overall judgement of the agent's recent work; "
                                                             "it is shown next to that work in the traces")


@tool("record_review", "Record a performance review of an agent: verdict, the numbers behind it, and the decision. "
      "The current measurements are stored with it, so your next review of the same agent shows whether the decision "
      "worked. Record one whenever you assess someone, also when you change nothing.", RecordReviewArgs, mutating=True)
async def record_review(ctx: ToolContext, args: RecordReviewArgs) -> str:
    a = _agent(args.subject_agent)
    if len(args.verdict.strip()) < 10 or not args.metrics:
        raise ToolError("A review needs a verdict and the metrics it rests on.")
    measured = await asyncio.to_thread(performance.snapshot, a.id)
    previous = await asyncio.to_thread(performance.since_last_review, a.id, measured)
    with session() as s:
        r = Review(subject_agent=a.id, subject_version=a.version, reviewer=ctx.agent_id, verdict=args.verdict.strip(),
                   metrics=args.metrics, measured=measured, decision=args.decision.strip())
        s.add(r)
        s.flush()
        rid = r.id
    events.emit("review.completed", agent_id=ctx.agent_id, subject_agent=a.id, verdict=args.verdict.strip()[:300],
                metrics=args.metrics, decision=args.decision.strip()[:300])
    last = (previous or {}).get("reviewed_at")
    since = datetime.fromisoformat(last) if last else now() - timedelta(hours=24)
    traces = await asyncio.to_thread(judgements.score_review, rid, a.id, since, args.rating, args.verdict.strip(),
                                     args.decision.strip(), ctx.agent_id)
    out = {"review_id": rid, "recorded_for": f"{a.id} v{a.version}", "shown_on_turns": len(traces)}
    if previous:
        out["since_previous_review"] = previous
    past = await asyncio.to_thread(change_log.history, a.id, None, 4)
    if past:
        out["past_changes_predicted_vs_observed"] = past
    return _json(out)


class ChangeHistoryArgs(BaseModel):
    problem: str | None = Field(default=None, description="Only attempts at this recurring problem (label), on any agent")
    agent_id: str | None = Field(default=None, description="Only changes to this agent")
    limit: int = Field(default=6, ge=1, le=20)


@tool("change_history", "The company's memory of improvement attempts: every hire, config change and firing with why it "
      "was made, what it was predicted to do, and what the measurements showed afterwards, including attempts that made "
      "things worse or were reverted. Filter by a recurring problem to see what was already tried against it, on any "
      "agent, before trying again. Also lists the problem labels in use.", ChangeHistoryArgs)
async def change_history(ctx: ToolContext, args: ChangeHistoryArgs) -> str:
    attempts = await asyncio.to_thread(change_log.history, args.agent_id, args.problem, args.limit)
    return _json({"problems_seen": change_log.known_problems(), "attempts": attempts})
