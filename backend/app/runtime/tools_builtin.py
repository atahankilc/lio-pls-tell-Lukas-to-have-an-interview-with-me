"""Tools every agent has: memory, talking to colleagues, cases, approvals.

These are the base kit. An agent's config lists additional tools (data, email,
management). Nothing here knows anything about a particular customer.
"""
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, Approval, Case
from app.core.tools import ToolContext, ToolError, tool
from app.runtime import memory, messaging

BASE_TOOLS = ["remember", "recall", "forget", "kb_write", "send_message", "list_colleagues",
              "open_case", "update_case", "list_cases", "get_case", "request_approval", "continue_later",
              "list_objectives", "set_objective"]


# ---------- memory ----------

class RememberArgs(BaseModel):
    subject: str = Field(description='What this is about, as a short key you will search by later, e.g. "supplier:<name>", "person:<name>", "customer:<id> data", "skill:contracts"')
    content: str = Field(description="The thing worth knowing next time, in one or two self-contained sentences")
    kind: str = Field(default="fact", description="fact | lesson | preference | contact_note")
    source: str = Field(default="", description="Where you learned it: file path, email thread, case id")


@tool("remember", "Save something to your own long-term memory. Your memory is the only thing you keep between turns: "
      "write down what you learn about data, people, suppliers and what works. Be specific and brief.", RememberArgs)
async def remember(ctx: ToolContext, args: RememberArgs) -> str:
    if ctx.dry_run:
        return "(dry run) noted"
    mid = memory.add(ctx.agent_id, args.subject, args.content, args.kind, args.source, ctx.customer_id)
    return f"remembered (#{mid})"


class RecallArgs(BaseModel):
    query: str = Field(default="", description="Keywords to look for")
    subject: str | None = Field(default=None, description="Restrict to a subject key or part of one")


@tool("recall", "Search your own memory and the company knowledge base. Your most recent memories are already in your "
      "context; use this to dig for older or specific ones.", RecallArgs)
async def recall(ctx: ToolContext, args: RecallArgs) -> str:
    rows = memory.search(ctx.agent_id, args.query, args.subject, limit=25)
    if not rows:
        return "nothing found"
    return "\n".join(f"#{m.id} [{'company' if m.agent_id is None else 'own'}] [{m.subject}] {m.content}"
                     + (f" (source: {m.source})" if m.source else "") for m in rows)


class ForgetArgs(BaseModel):
    memory_id: int


@tool("forget", "Delete one of your own memories that turned out to be wrong or outdated.", ForgetArgs)
async def forget(ctx: ToolContext, args: ForgetArgs) -> str:
    if ctx.dry_run:
        return "(dry run) would forget"
    return "forgotten" if memory.forget(args.memory_id, ctx.agent_id) else "not found among your memories"


class KbWriteArgs(BaseModel):
    subject: str = Field(description="Short key, as in remember")
    content: str = Field(description="A fact the whole company should know, verified, self-contained")
    source: str = Field(default="", description="Where it comes from")


@tool("kb_write", "Add a verified fact to the shared company knowledge base, visible to every colleague. Use it for "
      "things others will need (how a customer's data is organised, how a supplier behaves, who decides what), not for "
      "your private working notes.", KbWriteArgs)
async def kb_write(ctx: ToolContext, args: KbWriteArgs) -> str:
    if ctx.dry_run:
        return "(dry run) would add to the knowledge base"
    mid = memory.add(None, args.subject, args.content, "fact", args.source, ctx.customer_id, by=ctx.agent_id)
    return f"added to the knowledge base (#{mid})"


# ---------- colleagues ----------

class SendMessageArgs(BaseModel):
    to: str = Field(description='A colleague\'s id (see list_colleagues), or "human" for the person running the company')
    body: str = Field(description="What you want to tell or ask. They only see this text, so include what they need.")
    kind: str = Field(default="chat", description=(
        "task: you hand over work or need an answer; wakes the recipient now. "
        "chat: a question or conversation; wakes the recipient now. "
        "report: a result or status update; does NOT wake anyone, the recipient reads it at their next turn. "
        "Use report for anything that needs no action now. Messages to your own manager never wake them: they read "
        "them at their next turn, so do not message your manager to chase or to repeat a status."))


@tool("send_message", "Send a message to a colleague or to the human. This is how work moves between people here: hand "
      "over a task, ask a question, report a result. task and chat wake the recipient; report waits for their next "
      "turn.", SendMessageArgs, mutating=True)
async def send_message(ctx: ToolContext, args: SendMessageArgs) -> str:
    if args.to == ctx.agent_id:
        raise ToolError("you cannot message yourself; use remember for notes")
    if args.kind not in ("task", "chat", "report"):
        raise ToolError("kind must be task, chat or report")
    if args.to != "human":
        with session() as s:
            a = s.get(Agent, args.to)
            if a is None or a.status == "fired":
                ids = [x for x in s.scalars(select(Agent.id).where(Agent.status == "active")) if x != ctx.agent_id]
                raise ToolError(f"no colleague with id {args.to!r}. Active colleagues: {ids}")
    mid = messaging.send_message(ctx.agent_id, args.to, args.body, args.kind,
                                 thread_id=ctx.thread_id if args.to in ("human",) else None,
                                 meta={"case_id": ctx.case_id} if ctx.case_id else None)
    return f"sent (message #{mid})"


class NoArgs(BaseModel):
    pass


@tool("list_colleagues", "Who works here right now: id, name, title, what they are responsible for, who they report to "
      "and what they are doing.", NoArgs)
async def list_colleagues(ctx: ToolContext, args: NoArgs) -> str:
    with session() as s:
        rows = list(s.scalars(select(Agent).where(Agent.status == "active").order_by(Agent.created_at)))
    out = []
    for a in rows:
        you = " (you)" if a.id == ctx.agent_id else ""
        out.append(f"- {a.id}{you}: {a.name}, {a.title}. scope={a.scope or '-'} reports_to={a.manager_id or '-'} "
                   f"now: {a.activity or 'idle'}")
    return "\n".join(out) or "nobody"


# ---------- cases ----------

class EvidenceItem(BaseModel):
    source: str = Field(description="File path, table and row key, or email thread the evidence comes from")
    quote: str = Field(description="The exact text or values that support the claim")


class OpenCaseArgs(BaseModel):
    type: str = Field(description="Short snake_case key for the kind of problem; reuse existing keys when one fits")
    title: str = Field(description="One line a busy buyer understands")
    summary: str = Field(description="What is wrong, what it costs, what should happen next")
    evidence: list[EvidenceItem] = Field(default_factory=list, description="Every claim needs a source. No evidence, no case.")
    value_amount: float | None = Field(default=None, description="Money at stake as one number (exposure, overpayment, claim). Give it whenever it can be computed from the data; if not, say why in the summary")
    value_currency: str | None = Field(default=None, description="ISO currency code of value_amount")
    subject: dict = Field(default_factory=dict, description="Entities involved, with the identifiers used in the data")
    owner: str | None = Field(default=None, description="Colleague id who should own it; default is you")


@tool("open_case", "Open a case: one concrete problem you found for a customer, with evidence and money at stake. A case is "
      "how the company tracks work from finding to resolution. Check list_cases first so you do not open a duplicate.",
      OpenCaseArgs, mutating=True)
async def open_case(ctx: ToolContext, args: OpenCaseArgs) -> str:
    if not ctx.customer_id:
        raise ToolError("you have no customer in your scope; ask your manager which customer this is for")
    if not args.evidence:
        raise ToolError("a case needs at least one piece of evidence with its source")
    with session() as s:
        c = Case(customer_id=ctx.customer_id, type=args.type.strip().lower(), title=args.title[:300], summary=args.summary,
                 evidence=[e.model_dump() for e in args.evidence], value_amount=args.value_amount,
                 value_currency=(args.value_currency or None), subject=args.subject,
                 owner_agent_id=args.owner or ctx.agent_id, created_by=ctx.agent_id)
        s.add(c)
        s.flush()
        cid = c.id
    ctx.emit("case.opened", case_id=cid, case_type=args.type, title=args.title[:300], value_amount=args.value_amount,
             value_currency=args.value_currency, owner=args.owner or ctx.agent_id)
    if args.owner and args.owner != ctx.agent_id:
        messaging.send_message(ctx.agent_id, args.owner, f"I opened case #{cid} and assigned it to you: {args.title}\n\n{args.summary}",
                               kind="task", meta={"case_id": cid})
    return f"case #{cid} opened"


class UpdateCaseArgs(BaseModel):
    case_id: int
    status: str | None = Field(default=None, description="open | waiting_supplier | waiting_approval | resolved | dropped")
    summary: str | None = Field(default=None, description="New summary of where the case stands (replaces the old one)")
    add_evidence: list[EvidenceItem] = Field(default_factory=list)
    value_amount: float | None = None
    value_currency: str | None = None
    owner: str | None = Field(default=None, description="Hand the case to another colleague")


STATUSES = ("open", "waiting_supplier", "waiting_approval", "resolved", "dropped")


@tool("update_case", "Update a case: status, summary, new evidence, amount, or hand it to a colleague.", UpdateCaseArgs,
      mutating=True)
async def update_case(ctx: ToolContext, args: UpdateCaseArgs) -> str:
    if args.status and args.status not in STATUSES:
        raise ToolError(f"status must be one of {STATUSES}")
    with session() as s:
        c = s.get(Case, args.case_id)
        if c is None:
            raise ToolError(f"no case #{args.case_id}")
        if args.status:
            c.status = args.status
        if args.summary:
            c.summary = args.summary
        if args.add_evidence:
            c.evidence = list(c.evidence or []) + [e.model_dump() for e in args.add_evidence]
        if args.value_amount is not None:
            c.value_amount, c.value_currency = args.value_amount, args.value_currency or c.value_currency
        handed = args.owner and args.owner != c.owner_agent_id
        if args.owner:
            c.owner_agent_id = args.owner
        status, summary, title = c.status, c.summary, c.title
    ctx.emit("case.updated", case_id=args.case_id, status=status, summary=summary[:300])
    if handed:
        messaging.send_message(ctx.agent_id, args.owner, f"Case #{args.case_id} is yours now: {title}\n\n{summary}",
                               kind="task", meta={"case_id": args.case_id})
    return f"case #{args.case_id} updated ({status})"


class ListCasesArgs(BaseModel):
    status: str | None = Field(default=None, description="Filter by status")
    mine: bool = Field(default=False, description="Only cases you own")
    type: str | None = None


@tool("list_cases", "List cases with id, type, status, owner, amount and title.", ListCasesArgs)
async def list_cases(ctx: ToolContext, args: ListCasesArgs) -> str:
    with session() as s:
        q = select(Case).order_by(Case.updated_at.desc()).limit(60)
        if ctx.customer_id:
            q = q.where(Case.customer_id == ctx.customer_id)
        if args.status:
            q = q.where(Case.status == args.status)
        if args.mine:
            q = q.where(Case.owner_agent_id == ctx.agent_id)
        if args.type:
            q = q.where(Case.type == args.type)
        rows = list(s.scalars(q))
    if not rows:
        return "no cases"
    return "\n".join(f"#{c.id} [{c.type}] {c.status} owner={c.owner_agent_id} "
                     f"{'' if c.value_amount is None else f'{c.value_amount:,.0f} {c.value_currency or ''} '}{c.title}" for c in rows)


class GetCaseArgs(BaseModel):
    case_id: int


@tool("get_case", "Read one case in full: summary, evidence, approvals.", GetCaseArgs)
async def get_case(ctx: ToolContext, args: GetCaseArgs) -> str:
    with session() as s:
        c = s.get(Case, args.case_id)
        if c is None:
            raise ToolError(f"no case #{args.case_id}")
        aps = list(s.scalars(select(Approval).where(Approval.case_id == c.id)))
        ev = "\n".join(f"  - {e.get('source')}: {e.get('quote')}" for e in (c.evidence or []))
        ap = "\n".join(f"  - #{a.id} to {a.approver}: {a.status}. Q: {a.question} A: {a.answer or '-'}" for a in aps)
        return (f"Case #{c.id} [{c.type}] {c.status}, owner {c.owner_agent_id}, customer {c.customer_id}\n{c.title}\n"
                f"Amount: {c.value_amount} {c.value_currency or ''}\nSubject: {c.subject}\nSummary: {c.summary}\n"
                f"Evidence:\n{ev or '  (none)'}\nApprovals:\n{ap or '  (none)'}")


class RequestApprovalArgs(BaseModel):
    case_id: int
    approver: str = Field(description="The person or role at the customer who is allowed to decide this, per the customer's own rules")
    question: str = Field(description="The decision you need, answerable with yes or no, with the facts they need to decide")


@tool("request_approval", "Record that a decision is needed from a human at the customer. You never approve orders, "
      "prices, supplier releases or commercial changes yourself. This creates the approval record; you still have to "
      "reach the person (for example by email) and record their answer on the case.", RequestApprovalArgs, mutating=True)
async def request_approval(ctx: ToolContext, args: RequestApprovalArgs) -> str:
    with session() as s:
        c = s.get(Case, args.case_id)
        if c is None:
            raise ToolError(f"no case #{args.case_id}")
        a = Approval(case_id=args.case_id, requested_by=ctx.agent_id, approver=args.approver, question=args.question)
        s.add(a)
        c.status = "waiting_approval"
        s.flush()
        aid = a.id
    ctx.emit("approval.requested", approval_id=aid, case_id=args.case_id, approver=args.approver, question=args.question[:300])
    ctx.emit("case.updated", case_id=args.case_id, status="waiting_approval", summary="")
    return f"approval #{aid} requested from {args.approver}"


# ---------- own schedule ----------

class ContinueLaterArgs(BaseModel):
    minutes: int = Field(ge=2, le=4320, description="When to be woken again, in minutes from now")
    note: str = Field(description="What you will do then; you will be shown this note")


@tool("continue_later", "Wake yourself up later to continue unfinished work or to act on a deadline. Nothing else "
      "wakes you unless a message arrives, so use this whenever your work is not finished. Replaces your earlier "
      "follow-up.", ContinueLaterArgs, mutating=True)
async def continue_later(ctx: ToolContext, args: ContinueLaterArgs) -> str:
    messaging.schedule_followup(ctx.agent_id, args.minutes, args.note)
    return f"You will be woken in {args.minutes} minutes."


# ---------- objectives: what the company is trying to achieve ----------

OBJECTIVE_STATUSES = ("proposed", "active", "waiting", "done", "dropped")


def objective_dict(o) -> dict:
    return {"id": o.id, "customer_id": o.customer_id, "title": o.title, "why": o.why, "owner": o.owner_agent_id,
            "status": o.status, "progress": o.progress, "next_step": o.next_step, "waiting_for": o.waiting_for,
            "case_ids": o.case_ids, "created_by": o.created_by, "updated_at": o.updated_at.isoformat()}


class ListObjectivesArgs(BaseModel):
    include_closed: bool = False


@tool("list_objectives", "The company's current objectives: what we are trying to achieve for each customer, who "
      "owns it, where it stands, what is next and what it is waiting for.", ListObjectivesArgs)
async def list_objectives(ctx: ToolContext, args: ListObjectivesArgs) -> str:
    from app.runtime.models import Objective
    with session() as s:
        q = select(Objective).order_by(Objective.id)
        if not args.include_closed:
            q = q.where(Objective.status.in_(("proposed", "active", "waiting")))
        rows = [objective_dict(o) for o in s.scalars(q)]
    if not rows:
        return "No objectives yet. The CEO sets them with set_objective."
    return "\n".join(f"#{o['id']} [{o['status']}] {o['title']} (owner {o['owner'] or '-'}, customer {o['customer_id'] or '-'})"
                     f"\n   progress: {o['progress'] or '-'}\n   next: {o['next_step'] or '-'}"
                     + (f"\n   waiting for: {o['waiting_for']}" if o['waiting_for'] else "") for o in rows)


class SetObjectiveArgs(BaseModel):
    objective_id: int | None = Field(default=None, description="Omit to create a new objective")
    title: str | None = Field(default=None, description="The outcome, e.g. 'Find where the customer pays above contract'")
    why: str | None = Field(default=None, description="Why it matters to the customer (money, supply, compliance)")
    owner: str | None = Field(default=None, description="Agent id of the owner")
    status: str | None = Field(default=None, description="proposed | active | waiting | done | dropped")
    progress: str | None = Field(default=None, description="Where it stands now, one or two plain sentences the customer can read")
    next_step: str | None = None
    waiting_for: str | None = Field(default=None, description="Who or what it waits for and until when, as one plain sentence "
                                    "the customer can read (e.g. 'Dr. Vogt to confirm whether the renewal is signed, by "
                                    "Monday 14 December'); empty if not waiting")
    case_ids: list[int] | None = None
    customer_id: str | None = None


@tool("set_objective", "Create or update an objective. The CEO decides which objectives the company pursues; an "
      "objective's owner keeps its progress, next step and waiting_for true whenever they change.", SetObjectiveArgs,
      mutating=True)
async def set_objective(ctx: ToolContext, args: SetObjectiveArgs) -> str:
    from app.core import events
    from app.runtime.models import Objective
    if args.status and args.status not in OBJECTIVE_STATUSES:
        raise ToolError(f"status must be one of {OBJECTIVE_STATUSES}")
    with session() as s:
        if args.objective_id is None:
            if not args.title:
                raise ToolError("a new objective needs a title")
            o = Objective(title=args.title, customer_id=args.customer_id or ctx.customer_id, created_by=ctx.agent_id,
                          owner_agent_id=args.owner or ctx.agent_id)
            s.add(o)
        else:
            o = s.get(Objective, args.objective_id)
            if o is None:
                raise ToolError(f"no objective #{args.objective_id}")
        for f in ("title", "why", "status", "progress", "next_step", "waiting_for", "case_ids", "customer_id"):
            v = getattr(args, f)
            if v is not None:
                setattr(o, f, v)
        if args.owner is not None:
            o.owner_agent_id = args.owner
        s.flush()
        d = objective_dict(o)
    events.emit("objective.updated", agent_id=ctx.agent_id, customer_id=d["customer_id"], **{k: d[k] for k in (
        "id", "title", "owner", "status", "progress", "next_step", "waiting_for")})
    return f"objective #{d['id']} saved ({d['status']})"
