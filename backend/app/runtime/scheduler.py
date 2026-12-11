"""The clock. Wakes agents that have unread messages or a duty that is due.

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


def spend_by_provider() -> dict[str, float]:
    """Money spent so far across all runs, from the turns table."""
    out: dict[str, float] = {}
    with session() as s:
        for model, cost in s.execute(select(Turn.model, func.sum(Turn.cost_usd)).group_by(Turn.model)):
            provider = (model or "").split(":")[0]
            if provider in ("senior", "mid", "junior"):
                provider = getattr(settings, f"tier_{provider}").split(":")[0]
            out[provider or "unknown"] = round(out.get(provider or "unknown", 0.0) + float(cost or 0), 4)
    return out


async def _run(agent_id: str, trigger: str, msgs, duty) -> None:
    assert _sem is not None
    try:
        async with _sem:
            await agent_loop.run_turn(agent_id, trigger, messages=msgs, duty=duty)
            events.emit("budget.updated", spent_usd=spend_by_provider(), limit_usd=budget_limits())
    except Exception as e:  # never let one agent kill the clock
        log.exception("turn crashed for %s", agent_id)
        state["last_error"] = f"{agent_id}: {e}"
    finally:
        _busy.discard(agent_id)


async def _tick() -> None:
    with session() as s:
        agents = list(s.scalars(select(Agent).where(Agent.status == "active").order_by(Agent.created_at)))
    for a in agents:
        if a.id in _busy:
            continue
        # Quiet messages (reports) never wake an agent; they ride along with the next wake.
        msgs = messaging.unread(a.id) if messaging.has_wake(a.id) else []
        duty = None if msgs else _due_duty(a)
        if duty:
            msgs = messaging.unread(a.id)
        if not msgs and not duty:
            continue
        _busy.add(a.id)
        t = asyncio.get_running_loop().create_task(_run(a.id, "message" if msgs else "duty", msgs, duty))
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
    return {**state, "busy": sorted(_busy), "spend_usd": spend_by_provider(),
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
