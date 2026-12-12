"""The overseer's own tools (D-037). Config changes reuse the management tools under the loop's gate."""
import asyncio
import json

from pydantic import BaseModel, Field

from app.core.tools import ToolContext, ToolError, tool
from app.overseer import staffing


def _json(x) -> str:
    return json.dumps(x, default=str, ensure_ascii=False)[:12000]


class LoadArgs(BaseModel):
    customer_id: str | None = Field(default=None, description="One customer, or all when empty")


@tool("company_load", "Who carries which work: per owner the open, due and stalled cases, the oldest due work and the "
      "money; per supplier what the account lead still holds; case owners without cases. Use it before staffing.",
      LoadArgs)
async def company_load(ctx: ToolContext, args: LoadArgs) -> str:
    return _json(await asyncio.to_thread(staffing.company_load, args.customer_id))


class StaffArgs(BaseModel):
    customer_id: str
    supplier: str = Field(description="The supplier id as it appears in company_load")
    reason: str = Field(description="The numbers that make this necessary (open and due cases, oldest due hours)")
    expected_effect: str = Field(description="Your prediction, made now: what happens to load and the funnel in a day")


@tool("staff_supplier", "Give one supplier's open cases of one customer their own case owner, hired from the repository "
      "template if there is none, and hand the cases and their mail threads over from the account lead. New cases and "
      "mail with that supplier go to the owner from then on.", StaffArgs, mutating=True)
async def staff_supplier(ctx: ToolContext, args: StaffArgs) -> str:
    from app.management import guardrails
    reason = guardrails.require_reason(args.reason)
    if len(args.expected_effect.strip()) < 20:
        raise ToolError("Write the effect you expect, with a number, before staffing.")
    try:
        r = await asyncio.to_thread(staffing.staff_supplier, args.customer_id, args.supplier, by=ctx.agent_id,
                                    reason=reason, expected_effect=args.expected_effect)
    except ValueError as e:
        raise ToolError(str(e)) from e
    if not r["moved"] and r["hired"]:
        return f"Hired {r['owner']}, but the account lead holds no open case with {args.supplier}."
    return (f"{r['owner']} {'was hired and ' if r['hired'] else ''}now owns cases {r['moved']}. Prediction recorded.")


class ReleaseArgs(BaseModel):
    agent_id: str
    reason: str = Field(description="Why: its cases are done, or the numbers that show it is not needed")


@tool("release_owner", "End a case owner: its open cases and threads go back to the account lead, then it is fired.",
      ReleaseArgs, mutating=True)
async def release_owner(ctx: ToolContext, args: ReleaseArgs) -> str:
    from app.management import guardrails
    reason = guardrails.require_reason(args.reason)
    try:
        r = await asyncio.to_thread(staffing.release_owner, args.agent_id, by=ctx.agent_id, reason=reason)
    except ValueError as e:
        raise ToolError(str(e)) from e
    return f"{r['released']} released; cases {r['returned']} went back to {r['to']}."


class NoteArgs(BaseModel):
    text: str = Field(description="What the founder should know or look at, with the numbers")


@tool("note_founder", "Tell the founder something only a person can act on: an eval alarm, an uncalibrated judge that "
      "matters, a limit you hit. Shown in the UI.", NoteArgs)
async def note_founder(ctx: ToolContext, args: NoteArgs) -> str:
    ctx.emit("overseer.note", text=args.text[:2000])
    return "Noted for the founder."


class EvalArgs(BaseModel):
    customer_id: str | None = None


@tool("eval_overview", "Read-only: every evaluator with its version, whether its scores count (calibrated), the judges' "
      "measured error rates and alarms, and the outcome funnel per customer. You may not change any of it.", EvalArgs)
async def eval_overview(ctx: ToolContext, args: EvalArgs) -> str:
    from sqlalchemy import select

    from app.core.db import session
    from app.core.models import Customer
    from app.evals import calibration, funnel
    with session() as s:
        ids = [args.customer_id] if args.customer_id else list(s.scalars(select(Customer.id)))
    out = {"evals": await asyncio.to_thread(calibration.status),
           "funnel": {cid: await asyncio.to_thread(funnel.funnel, cid) for cid in ids}}
    return _json(out)
