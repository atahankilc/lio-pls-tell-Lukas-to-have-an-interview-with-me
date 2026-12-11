"""Runtime routes: start and stop the company, turns, approvals."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Approval, Case, now
from app.runtime import messaging, scheduler
from app.runtime.models import Turn

router = APIRouter(prefix="/api/runtime", tags=["runtime"])


@router.get("/status")
def get_status():
    return scheduler.status()


@router.post("/resume")
def resume():
    """Start the clock: agents begin to work and spend money."""
    return scheduler.resume()


@router.post("/pause")
def pause():
    return scheduler.pause()


@router.get("/turns")
def turns(agent_id: str | None = None, limit: int = 100):
    with session() as s:
        q = select(Turn).order_by(Turn.id.desc()).limit(limit)
        if agent_id:
            q = q.where(Turn.agent_id == agent_id)
        return [{"id": t.id, "agent_id": t.agent_id, "agent_version": t.agent_version, "trigger": t.trigger,
                 "status": t.status, "model": t.model, "tier": t.tier, "case_id": t.case_id, "summary": t.summary,
                 "error": t.error, "llm_calls": t.llm_calls, "tool_calls": t.tool_calls, "tool_errors": t.tool_errors,
                 "tools_used": t.tools_used, "tool_call_log": t.tool_call_log, "input_tokens": t.input_tokens, "output_tokens": t.output_tokens,
                 "cost_usd": t.cost_usd, "trace_id": t.trace_id, "trace_url": t.trace_url, "dry_run": t.dry_run,
                 "started_at": t.started_at.isoformat(),
                 "finished_at": t.finished_at.isoformat() if t.finished_at else None} for t in s.scalars(q)]


class Decision(BaseModel):
    status: str  # approved | rejected
    answer: str = ""


@router.post("/approvals/{approval_id}/decide")
def decide(approval_id: int, body: Decision):
    """A human decides an approval from the UI. The requesting agent is told."""
    if body.status not in ("approved", "rejected"):
        raise HTTPException(400, "status must be approved or rejected")
    with session() as s:
        a = s.get(Approval, approval_id)
        if a is None:
            raise HTTPException(404, "no such approval")
        a.status, a.answer, a.decided_at = body.status, body.answer, now()
        case = s.get(Case, a.case_id) if a.case_id else None
        requested_by, case_id, question = a.requested_by, a.case_id, a.question
        customer_id = case.customer_id if case else None
    events.emit("approval.decided", agent_id=requested_by, customer_id=customer_id, approval_id=approval_id,
                case_id=case_id, status=body.status, answer=body.answer)
    messaging.send_message("human", requested_by,
                           f"Decision on approval #{approval_id} (case #{case_id}): {body.status.upper()}. "
                           f"{body.answer}\nQuestion was: {question}", kind="task", meta={"case_id": case_id})
    return {"ok": True}


@router.get("/objectives")
def objectives(include_closed: bool = False):
    """What the company is trying to achieve, who owns it, and what it waits for."""
    from app.runtime.models import Objective
    from app.runtime.tools_builtin import objective_dict
    with session() as s:
        q = select(Objective).order_by(Objective.id)
        if not include_closed:
            q = q.where(Objective.status.in_(("proposed", "active", "waiting")))
        return [objective_dict(o) for o in s.scalars(q)]


@router.get("/cases/{case_id}/timeline")
def case_timeline(case_id: int):
    """The story of one case from discovery to outcome: who learned what, talked to whom, sent what, got what back."""
    from app.runtime import timeline
    t = timeline.build(case_id)
    if t is None:
        raise HTTPException(404, "no such case")
    return t
