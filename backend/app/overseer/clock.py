"""When the overseer wakes. Code decides from numbers; the overseer decides what to do (D-037)."""
import asyncio
import json
import logging
import time
from datetime import timedelta

from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Agent, Message, now
from app.overseer import staffing
from app.runtime import messaging, registry, roles

log = logging.getLogger("overseer")
OVERSEER_ID = "overseer"
TICK_SECONDS = 60
COOLDOWN = {"load": 3600, "stall": 6 * 3600, "eval_alarm": 6 * 3600, "idle_owner": 6 * 3600}
_last: dict[str, float] = {}


def ensure_overseer() -> str | None:
    """Hire the overseer from its template if the company has none; keep it in step with the template."""
    meta, body = roles.load(roles.OVERSEER)
    want = {"system_prompt": body, "tools": list(meta.get("tools", [])), "tier": meta.get("tier", "senior"),
            "max_steps": meta.get("max_steps")}
    with session() as s:
        a = s.get(Agent, OVERSEER_ID)
        taken = set(s.scalars(select(Agent.name)))
    if a is not None and a.status != "fired":
        try:
            registry.update_agent(a.id, want, by="system",
                                  reason=f"role template {roles.OVERSEER}@{roles.template_version(roles.OVERSEER)}")
        except ValueError:
            pass
        return None
    name = next((n for n in ("Vera", "Odile", "Amara", "Hedda") if n not in taken), "Overseer")
    spec = registry.AgentSpec(name=name, title=meta.get("title", "Overseer"), role=roles.OVERSEER, system_prompt=body,
                              tier=want["tier"], max_steps=want["max_steps"], tools=want["tools"],
                              appearance=meta.get("appearance", {}), id=OVERSEER_ID)
    registry.hire_agent(spec, by="system", reason=f"Overseer from template {roles.OVERSEER}@"
                                                  f"{roles.template_version(roles.OVERSEER)} (D-037)")
    return OVERSEER_ID


def triggers() -> tuple[list[str], dict]:
    """Reasons to wake the overseer now, with the numbers."""
    from app.evals import calibration
    load = staffing.company_load()
    lim = load["limits"]
    reasons = []
    over = [o for o in load["owners"] if o["overloaded"]]
    if over:
        reasons.append("load: " + "; ".join(f"{o['agent_id']} has {o['open']} open, {o['due']} due, oldest due "
                                            f"{o['oldest_due_hours']} h" for o in over))
    stalled = sum(o["stalled"] for o in load["owners"])
    if stalled:
        reasons.append(f"stall: {stalled} open case(s) without any update for {lim['stall_hours']:.0f} h")
    alarms = [a for a in (calibration.alarm(j) for j in (calibration.MAIL_JUDGE, calibration.CASE_JUDGE)) if a]
    if alarms:
        reasons.append("eval_alarm: " + "; ".join(alarms))
    if load["idle_case_owners"]:
        reasons.append(f"idle_owner: {', '.join(load['idle_case_owners'])} hold no open case")
    return reasons, load


def _busy() -> bool:
    """The overseer still has unread messages: do not pile up wakes."""
    with session() as s:
        return s.scalar(select(Message.id).where(Message.to_id == OVERSEER_ID, Message.read_at.is_(None)).limit(1)) \
            is not None


def tick(clock: float | None = None) -> list[str]:
    """One check. Returns the reasons it woke the overseer for (empty if it did not)."""
    t = clock if clock is not None else time.time()
    with session() as s:
        a = s.get(Agent, OVERSEER_ID)
        if a is None or a.status != "active":
            return []
    reasons, load = triggers()
    due = [r for r in reasons if t - _last.get(r.split(":")[0], 0) >= COOLDOWN.get(r.split(":")[0], 3600)]
    review_s = load["limits"]["review_hours"] * 3600
    if t - _last.setdefault("review", t) >= review_s:
        due.append(f"review: periodic review ({load['limits']['review_hours']:.0f} h)")
    if not due or _busy():
        return []
    for r in due:
        _last[r.split(":")[0]] = t
    _last["review"] = t
    table = {"owners": load["owners"], "lead_cases_by_supplier": load["lead_cases_by_supplier"][:15],
             "idle_case_owners": load["idle_case_owners"]}
    messaging.send_message("system", OVERSEER_ID, "Wake: " + " | ".join(due) + "\n\nLoad:\n" +
                           json.dumps(table, default=str)[:8000], kind="task")
    events.emit("overseer.woke", agent_id=OVERSEER_ID, reasons=due)
    return due


async def run() -> None:
    while True:
        try:
            await asyncio.to_thread(tick)
        except Exception:
            log.warning("overseer tick failed", exc_info=True)
        await asyncio.sleep(TICK_SECONDS)


def reset_clock() -> None:
    _last.clear()


def recent_wakes(hours: int = 24) -> int:
    from app.core.models import Event
    with session() as s:
        return len(list(s.scalars(select(Event.id).where(Event.type == "overseer.woke",
                                                         Event.ts > now() - timedelta(hours=hours)))))
