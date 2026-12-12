"""The clock. Wakes agents for inbound mail and messages, due cases, follow-ups and duties.

The scheduler starts PAUSED so that starting the API never spends money by
itself. Resume it from the UI or with POST /api/runtime/resume.
"""
import asyncio
import hashlib
import logging
from datetime import timedelta

from sqlalchemy import func, select

from app.core import events
from app.core.config import settings
from app.core.db import session
from app.core.models import Agent, now
from app.runtime import agent as agent_loop
from app.runtime import llm, messaging
from app.runtime.models import DutyRun, Turn

log = logging.getLogger("runtime.scheduler")

TICK_SECONDS = 3
MAX_PARALLEL = 4

state = {"running": False, "started_at": None, "last_error": ""}
_busy: set[str] = set()
_tasks: set[asyncio.Task] = set()
_loop_task: asyncio.Task | None = None
_sem: asyncio.Semaphore | None = None


def _duty_key(instruction: str) -> str:
    return hashlib.sha1(instruction.encode()).hexdigest()[:16]


def _due_duty(a: Agent) -> str | None:
    duties = a.duties or []
    if not duties:
        return None
    with session() as s:
        last = {d.duty_key: d.last_run for d in s.scalars(select(DutyRun).where(DutyRun.agent_id == a.id))}
        for d in duties:
            instr = (d.get("instruction") or "").strip()
            if not instr:
                continue
            every = max(1, int(d.get("every_minutes") or 60))
            key = _duty_key(instr)
            if key not in last or now() - last[key] >= timedelta(minutes=every):
                # A duty that finds nothing new to look at costs a model call for nothing: skip it until
                # something has happened in the company since its last run (unless the duty says always).
                if key in last and not d.get("always") and not _anything_new(s, a.id, last[key]):
                    continue
                row = s.get(DutyRun, (a.id, key))
                if row:
                    row.last_run = now()
                else:
                    s.add(DutyRun(agent_id=a.id, duty_key=key, last_run=now()))
                return instr
    return None


IGNORED_FOR_DUTIES = ("budget.updated", "agent.activity", "agent.moved", "company.resumed", "company.paused")


def _anything_new(s, agent_id: str, since) -> bool:
    """True if anyone but this agent did something since `since` (agent turns, mail, cases, data)."""
    from app.core.models import Event
    q = (select(Event.id).where(Event.ts > since, Event.type.notin_(IGNORED_FOR_DUTIES),
                                (Event.agent_id.is_(None)) | (Event.agent_id != agent_id)).limit(1))
    return s.scalar(q) is not None


def budget_limits() -> dict[str, float]:
    """USD credit per provider; override with BUDGET_ANTHROPIC_USD / BUDGET_OPENAI_USD."""
    import os
    return {"anthropic": float(os.environ.get("BUDGET_ANTHROPIC_USD") or 100),
            "openai": float(os.environ.get("BUDGET_OPENAI_USD") or 150)}


def _provider(model: str) -> str:
    provider = (model or "").split(":")[0]
    if provider in ("senior", "mid", "junior"):
        provider = getattr(settings, f"tier_{provider}").split(":")[0]
    return provider or "unknown"


def spend_by_provider() -> dict[str, float]:
    """Money spent so far across all runs: the llm_calls ledger (every model call, inside turns or
    not), plus the cost of turns that ran before the ledger existed."""
    from app.runtime.models import LLMCall
    out: dict[str, float] = {}
    with session() as s:
        first = s.scalar(select(func.min(LLMCall.at)))
        for provider, cost in s.execute(select(LLMCall.provider, func.sum(LLMCall.cost_usd)).group_by(LLMCall.provider)):
            out[provider or "unknown"] = round(out.get(provider or "unknown", 0.0) + float(cost or 0), 4)
        tq = select(Turn.model, func.sum(Turn.cost_usd)).group_by(Turn.model)
        if first is not None:
            tq = tq.where(Turn.started_at < first)
        for model, cost in s.execute(tq):
            p = _provider(model)
            out[p] = round(out.get(p, 0.0) + float(cost or 0), 4)
    return out


# what a call without an agent was for, by generation name prefix
SPEND_KINDS = (("ingest-", "intake"), ("extract-company-model", "intake"), ("document-", "intake"),
               ("map-entity", "detection"), ("mail-check", "mail checks"), ("judge-", "evals"),
               ("benchmark", "evals"), ("calibration", "evals"))


def spend_by_kind() -> dict[str, float]:
    """Ledger spend by what it was for: agents (their turns and the documents they read), workers,
    intake, detection, mail checks, evals, other."""
    from app.runtime.models import LLMCall
    out: dict[str, float] = {}
    with session() as s:
        rows = s.execute(select(LLMCall.name, LLMCall.agent_id.is_(None), func.sum(LLMCall.cost_usd))
                         .group_by(LLMCall.name, LLMCall.agent_id.is_(None)))
        for name, no_agent, cost in rows:
            name = name or ""
            if name.startswith("worker"):
                kind = "workers"
            elif not no_agent:
                kind = "agents"
            else:
                kind = next((k for prefix, k in SPEND_KINDS if name.startswith(prefix)), "other")
            out[kind] = round(out.get(kind, 0.0) + float(cost or 0), 4)
    return out


def _case_snapshot(case_ids: list[int]) -> dict[int, tuple]:
    from app.core.models import Case
    with session() as s:
        # the next action's text and time are left out: rewriting them is not progress (D-050)
        return {c.id: (c.stage, c.waiting_on, c.resolution, len(c.evidence or []), c.summary)
                for c in s.scalars(select(Case).where(Case.id.in_(case_ids or [-1])))}


def _mail_on_cases_since(case_ids: list[int], since) -> set[int]:
    from app.core.models import Approval
    from app.mail.models import MailMessage, MailThread
    with session() as s:
        rows = s.execute(select(MailThread.id, MailThread.case_id).join(MailMessage, MailMessage.thread_id == MailThread.id)
                         .where(MailMessage.direction == "out", MailMessage.at >= since)).all()
        linked = dict(s.execute(select(Approval.mail_thread_id, Approval.case_id)
                                .where(Approval.case_id.in_(case_ids or [-1]))).all())
    return {cid for tid, cid in rows if cid in case_ids} | {linked[tid] for tid, _ in rows if tid in linked}


def guard_idle_cases(case_ids: list[int], before: dict[int, tuple], since) -> list[int]:
    """A case turn that changed nothing on a due case pushes it 30 minutes and counts an idle wake."""
    from app.core.models import Case
    from app.runtime import cases, decisions
    moved = _mail_on_cases_since(case_ids, since)
    after = _case_snapshot(case_ids)
    stalled = []
    for cid in case_ids:
        if cid in moved or after.get(cid) != before.get(cid):
            continue
        with session() as s:
            c = s.get(Case, cid)
            if c is None or c.stage == "closed":
                continue
            if c.next_action_at and c.next_action_at > now() + cases.IDLE_PUSH:
                continue  # the owner chose to wait for a date (D-062, D-066): a decision, not an idle wake
            c.idle_wakes = (c.idle_wakes or 0) + 1
            c.next_action_at = now() + cases.IDLE_PUSH
            if c.idle_wakes >= cases.STALL_AFTER:
                stalled.append(cid)
        decisions.emit_case(cid, None)
    return stalled


async def _run(agent_id: str, trigger: str, msgs, duty, case_ids: list[int] | None = None) -> None:
    assert _sem is not None
    case_ids = case_ids or []
    before = _case_snapshot(case_ids)
    started = now()
    try:
        async with _sem:
            await agent_loop.run_turn(agent_id, trigger, messages=msgs, duty=duty, due_case_ids=case_ids)
            events.emit("budget.updated", spent_usd=spend_by_provider(), by_kind=spend_by_kind(), limit_usd=budget_limits())
        if case_ids:
            guard_idle_cases(case_ids, before, started)
    except Exception as e:  # never let one agent kill the clock
        log.exception("turn crashed for %s", agent_id)
        state["last_error"] = f"{agent_id}: {e}"
    finally:
        _busy.discard(agent_id)


def next_wake(a: Agent) -> tuple[str, list, str | None, list[int]] | None:
    """What wakes this agent now, in the order of docs/architecture.md (The clock): inbound mail and messages,
    due cases, follow-ups (part of messages), duties."""
    from app.runtime import cases
    msgs = messaging.unread(a.id) if messaging.has_wake(a.id) else []
    due = [c.id for c in cases.due_cases(a.id, 3)]
    if msgs:
        return "message", msgs, None, due
    if due:
        return "case", messaging.unread(a.id), None, due
    duty = _due_duty(a)
    if duty:
        return "duty", messaging.unread(a.id), duty, []
    return None


async def _tick() -> None:
    with session() as s:
        agents = list(s.scalars(select(Agent).where(Agent.status == "active").order_by(Agent.created_at)))
    for a in agents:
        if a.id in _busy:
            continue
        w = next_wake(a)
        if w is None:
            continue
        trigger, msgs, duty, case_ids = w
        _busy.add(a.id)
        t = asyncio.get_running_loop().create_task(_run(a.id, trigger, msgs, duty, case_ids))
        _tasks.add(t)
        t.add_done_callback(_tasks.discard)


async def _clock() -> None:
    while True:
        if state["running"]:
            try:
                await _tick()
            except Exception as e:
                log.exception("tick failed")
                state["last_error"] = str(e)
        await asyncio.sleep(TICK_SECONDS)


def resume() -> dict:
    state.update(running=True, started_at=now().isoformat())
    events.emit("company.resumed")
    return status()


def pause() -> dict:
    state["running"] = False
    events.emit("company.paused")
    return status()


def status() -> dict:
    return {**state, "busy": sorted(_busy), "spend_usd": spend_by_provider(), "spend_by_kind": spend_by_kind(),
            "llm_ready": not _llm_is_stub()}


def _llm_is_stub() -> bool:
    return "NotImplementedError" in (llm.call.__code__.co_names or ())


def startup() -> None:
    global _loop_task, _sem
    _sem = asyncio.Semaphore(MAX_PARALLEL)
    _loop_task = asyncio.get_running_loop().create_task(_clock())


def shutdown() -> None:
    state["running"] = False
    if _loop_task:
        _loop_task.cancel()
    for t in list(_tasks):
        t.cancel()
