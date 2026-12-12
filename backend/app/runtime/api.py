"""Runtime routes: start and stop the company, turns, approvals."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Approval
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
    option: str | None = None  # the chosen option's letter
    status: str | None = None  # legacy: approved = the recommended option, rejected = do nothing
    answer: str = ""


@router.post("/approvals/{approval_id}/decide")
def decide(approval_id: int, body: Decision):
    """The founder decides a decision request from the UI, standing in for the decider. The owner is told."""
    from app.core.tools import ToolError
    from app.runtime import decisions
    with session() as s:
        a = s.get(Approval, approval_id)
        if a is None:
            raise HTTPException(404, "no such approval")
        opts = [o["key"] for o in a.options or []]
        recommended = a.recommended
    option = body.option
    if option is None and body.status in ("approved", "rejected"):
        option = recommended if body.status == "approved" else (opts[-1] if opts else None)
    try:
        out = decisions.decide_by_human(approval_id, option, body.answer)
    except ToolError as e:
        raise HTTPException(400, str(e)) from e
    events.emit("approval.decided", agent_id=out["requested_by"], customer_id=out["customer_id"],
                approval_id=approval_id, case_id=out["case_id"], status="decided", option=out["option"],
                answer=body.answer)
    messaging.send_message("human", out["requested_by"],
                           f"Decision on request #{approval_id} (case #{out['case_id']}): option {out['option'] or '-'}. "
                           f"{body.answer}\nRequest was: {out['question']}", kind="task", meta={"case_id": out["case_id"]})
    return {"ok": True, "option": out["option"]}


@router.get("/outcomes")
def outcomes(customer_id: str | None = None, since: str | None = None):
    """Outcome numbers per docs/architecture.md (Outcome numbers): what each step's run is measured on."""
    from app.runtime import outcomes as oc
    return oc.report(customer_id, since)


@router.get("/scorecard")
def scorecard(customer_id: str | None = None, since: str | None = None):
    """The value scorecard (D-049): warning lead time, detection precision, time to resolution, supplier
    responsiveness, outcomes with proof, buyer effort, disruption avoided. See docs/value-scorecard.md."""
    from app.runtime import scorecard as sc
    return sc.report(customer_id, since)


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


@router.get("/cases/{case_id}/flow")
def case_flow(case_id: int):
    """One case as a flow in lanes (data, team, checks, customer, supplier): every actor's act, why, and the end."""
    from app.runtime import caseflow
    f = caseflow.build(case_id)
    if f is None:
        raise HTTPException(404, "no such case")
    return f
