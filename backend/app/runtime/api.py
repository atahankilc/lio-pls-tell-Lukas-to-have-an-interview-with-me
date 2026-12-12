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


@router.get("/people")
def get_people(customer_id: str | None = None):
    """The people we know at the customer and its suppliers: title, mail exchanged, whether they are away."""
    from app.runtime.people import people
    return people(customer_id)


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
                answer=body.answer, by="human", recommended=out["recommended"])
    messaging.send_message("human", out["owner"], out["instruction"], kind="task",
                           meta={"case_id": out["case_id"]})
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


# ---------- human in the loop (D-054) ----------

@router.get("/needs-you")
def needs_you(customer_id: str | None = None, case_id: int | None = None):
    """What waits for a person, case by case: held mail, decision requests, stuck cases."""
    from app.runtime import inbox
    if case_id is not None:
        return {"items": inbox.needs_you(customer_id, case_id)}
    return inbox.summary(customer_id)


@router.post("/approvals/{approval_id}/forward")
async def forward(approval_id: int):
    """Send a decision request that waits in the panel to its named decider by mail."""
    from app.core.tools import ToolError
    from app.runtime import decisions
    try:
        return await decisions.forward_by_mail(approval_id)
    except ToolError as e:
        raise HTTPException(409, str(e)) from e


class Hint(BaseModel):
    text: str


@router.post("/cases/{case_id}/hint")
def case_hint(case_id: int, body: Hint):
    from app.runtime import inbox
    if not body.text.strip():
        raise HTTPException(422, "text is empty")
    try:
        return {"message_id": inbox.hint(case_id, body.text)}
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/autonomy")
def autonomy_policies(customer_id: str | None = None):
    """Per mail intent: does it wait for a person after the checks, and the record a change would rest on."""
    from app.runtime import autonomy, feedback
    stats = feedback.review_stats(customer_id)
    out = []
    for intent in autonomy.INTENTS:
        p = autonomy.policy_for(intent, customer_id)
        out.append({"intent": intent, "tier": p.tier if p else 2, "hold": p.hold if p else True,
                    "set_by": p.set_by if p else "", "to": list(autonomy.INTENTS[intent]),
                    "stats": stats.get(intent, {"approved": 0, "edited": 0, "rejected": 0, "auto_sent": 0,
                                                "reviewed": 0, "unchanged_rate": None})})
    return out


class HoldBody(BaseModel):
    hold: bool
    customer_id: str | None = None
    reason: str = ""


@router.put("/autonomy/{intent}")
def set_autonomy(intent: str, body: HoldBody):
    from app.runtime import autonomy
    try:
        p = autonomy.set_hold(intent, body.customer_id, body.hold, by="human", reason=body.reason)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return {"intent": p.intent, "hold": p.hold, "customer_id": p.customer_id}


@router.get("/lessons")
def lessons(customer_id: str | None = None):
    """Rules learned from people's corrections; every agent's briefing and the mail checker use them."""
    from app.runtime import feedback
    return feedback.lessons(customer_id)


@router.delete("/lessons/{claim_id}")
def drop_lesson(claim_id: int):
    from app.runtime import feedback
    if not feedback.drop_lesson(claim_id):
        raise HTTPException(404, "no such active lesson")
    return {"ok": True}


# ---------- standing "no need to ask me" (D-055) ----------

def grant_dict(g) -> dict:
    return {"id": g.id, "customer_id": g.customer_id, "scope": g.scope, "key": g.key, "label": g.label,
            "granted_by": g.granted_by, "reason": g.reason, "created_at": g.created_at.isoformat()}


@router.get("/autonomy/grants")
def grants(customer_id: str | None = None, case_id: int | None = None):
    """Scopes whose mail goes out after the checks without asking a person."""
    from sqlalchemy import select as _select

    from app.runtime.models import AutonomyGrant
    with session() as s:
        q = _select(AutonomyGrant).where(AutonomyGrant.revoked_at.is_(None)).order_by(AutonomyGrant.id.desc())
        if customer_id:
            q = q.where(AutonomyGrant.customer_id == customer_id)
        if case_id is not None:
            q = q.where(AutonomyGrant.scope == "case", AutonomyGrant.key == str(case_id))
        return [grant_dict(g) for g in s.scalars(q)]


class GrantBody(BaseModel):
    scope: str
    key: str
    customer_id: str | None = None
    label: str = ""
    reason: str = ""


@router.post("/autonomy/grants")
async def add_grant(body: GrantBody):
    """The grant counts from now on, and the held mail it covers goes out now, after the checks again (D-057)."""
    import asyncio

    from app.runtime import autonomy
    try:
        g = autonomy.grant(body.scope, body.key, customer_id=body.customer_id, label=body.label, reason=body.reason)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    covered = autonomy.drafts_covered(g.id)
    if covered:
        task = asyncio.create_task(autonomy.release(g.id, covered))
        _releases.add(task)
        task.add_done_callback(_releases.discard)
    return {**grant_dict(g), "releasing": covered}


_releases: set = set()


@router.delete("/autonomy/grants/{grant_id}")
def drop_grant(grant_id: int):
    from app.runtime import autonomy
    if not autonomy.revoke(grant_id):
        raise HTTPException(404, "no such active grant")
    return {"ok": True}
