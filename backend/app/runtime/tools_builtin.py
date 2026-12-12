"""Tools every agent has (knowledge tools live in app.knowledge.tools): talking to colleagues, cases, decision requests.

These are the base kit. An agent's config lists additional tools (data, email,
management). Nothing here knows anything about a particular customer.
"""
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, Case, now
from app.core.tools import ToolContext, ToolError, tool
from app.runtime import cases, decisions, messaging

BASE_TOOLS = ["note", "knowledge", "who_decides", "company_people", "search_documents", "propose_doc_type",
              "send_message", "list_colleagues",
              "open_case", "update_case", "close_case", "list_cases", "get_case", "list_case_types",
              "propose_case_type", "request_decision", "record_decision", "continue_later",
              "list_objectives", "set_objective"]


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
        raise ToolError("you cannot message yourself; use note for facts and continue_later to come back")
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


# ---------- cases (D-022: one owner, a registry of types, an exit rule) ----------

class EvidenceItem(BaseModel):
    source: str = Field(description="File path, table and row key, or email thread the evidence comes from")
    quote: str = Field(description="The exact text or values that support the claim")


class OpenCaseArgs(BaseModel):
    type: str = Field(description="A case type key from list_case_types. If none fits, propose one with propose_case_type first")
    title: str = Field(description="One line a busy buyer understands")
    summary: str = Field(description="What is wrong, the evidence, what it costs, what should happen")
    evidence: list[EvidenceItem] = Field(default_factory=list, description="Every claim needs a source. No evidence, no case.")
    value_amount: float | None = Field(default=None, description="Money at stake as one number (exposure, overpayment, claim). Give it whenever it can be computed from the data; if not, say why in the summary")
    value_currency: str | None = Field(default=None, description="ISO currency code of value_amount")
    subject: dict = Field(default_factory=dict, description="Entities involved, with the identifiers used in the data")
    next_action: str = Field(description="The first thing you will do to move it to a resolution (usually: write to the supplier)")
    next_action_at: str | None = Field(default=None, description="ISO time for it; default now")
    deadline_at: str | None = Field(default=None, description="A deadline from the data (contract end, notice deadline, due date), ISO")
    owner: str | None = Field(default=None, description="Colleague id who should own it; default is you")


def _case_types_hint(customer_id: str | None) -> str:
    return ", ".join(t.key for t in cases.list_types(customer_id))


@tool("open_case", "Open a case: one concrete problem you found for a customer, with evidence and money at stake. A case "
      "is a record that ends in a resolution of its type (list_case_types). Check list_cases first so you do not open "
      "a duplicate.", OpenCaseArgs, mutating=True)
async def open_case(ctx: ToolContext, args: OpenCaseArgs) -> str:
    if not ctx.customer_id:
        raise ToolError("you have no customer in your scope")
    if not args.evidence:
        raise ToolError("a case needs at least one piece of evidence with its source")
    key = args.type.strip().lower()
    if cases.get_type(key, ctx.customer_id) is None:
        raise ToolError(f"unknown case type {key!r}. Types: {_case_types_hint(ctx.customer_id)}. If none fits, "
                        "propose_case_type first.")
    nxt, _ = cases.cap_schedule(cases.parse_when(args.next_action_at) or now())
    with session() as s:
        c = Case(customer_id=ctx.customer_id, type=key, title=args.title[:300], summary=args.summary,
                 evidence=[e.model_dump() for e in args.evidence], value_amount=args.value_amount,
                 value_currency=(args.value_currency or None), subject=args.subject, stage="evidenced",
                 next_action=args.next_action, next_action_at=nxt, deadline_at=cases.parse_when(args.deadline_at),
                 owner_agent_id=args.owner or ctx.agent_id, created_by=ctx.agent_id, status="open")
        s.add(c)
        s.flush()
        cid = c.id
    ctx.emit("case.opened", case_id=cid, case_type=key, title=args.title[:300], value_amount=args.value_amount,
             value_currency=args.value_currency, owner=args.owner or ctx.agent_id)
    if args.owner and args.owner != ctx.agent_id:
        messaging.send_message(ctx.agent_id, args.owner, f"I opened case #{cid} and assigned it to you: {args.title}\n\n{args.summary}",
                               kind="task", meta={"case_id": cid})
    cases.place_agent(ctx, cid)
    return f"case #{cid} opened ({key}); next action due {nxt.astimezone().strftime('%H:%M')}"


class UpdateCaseArgs(BaseModel):
    case_id: int
    stage: str | None = Field(default=None, description="detected | evidenced | routed | action_out | awaiting | decided | "
                              "executing | verified. Closing is close_case")
    next_action: str | None = Field(default=None, description="What you do next")
    next_action_at: str | None = Field(default=None, description="ISO time when; this wakes you. Kept near (later times are brought forward), except "
                                "when a supplier gave a date: with waiting_on supplier and their words in wait_reason, set "
                                "their date; their reply wakes you earlier")
    waiting_on: str | None = Field(default=None, description='"" | supplier | decision | customer | data | watch '
                                   '(watch: nothing can be done now, e.g. the goods already left the supplier; the '
                                   'case sleeps until next_action_at, such as the arrival date)')
    wait_reason: str | None = Field(default=None, description="Why you wait: the date or condition a counterpart gave, in their words")
    deadline_at: str | None = None
    summary: str | None = Field(default=None, description="New summary of the finding (replaces the old one)")
    add_evidence: list[EvidenceItem] = Field(default_factory=list)
    value_amount: float | None = None
    value_currency: str | None = None
    owner: str | None = Field(default=None, description="Hand the case to another colleague")


@tool("update_case", "Move a case: stage, next action and when, what it waits on, new evidence, amount, or hand it "
      "over. Only the owner writes to a case.", UpdateCaseArgs, mutating=True)
async def update_case(ctx: ToolContext, args: UpdateCaseArgs) -> str:
    if args.stage == "closed":
        raise ToolError("close a case with close_case and a resolution of its type")
    if args.stage and args.stage not in cases.STAGES:
        raise ToolError(f"stage must be one of {cases.STAGES[:-1]}")
    if args.waiting_on is not None and args.waiting_on not in cases.WAITING_ON:
        raise ToolError(f"waiting_on must be one of {cases.WAITING_ON}")
    with session() as s:
        c = s.get(Case, args.case_id)
        if c is None:
            raise ToolError(f"no case #{args.case_id}")
        if c.stage == "closed":
            raise ToolError(f"case #{c.id} is closed ({c.resolution})")
        if c.owner_agent_id and c.owner_agent_id != ctx.agent_id:
            raise ToolError(f"case #{c.id} is owned by {c.owner_agent_id}; only the owner writes to it")
        nxt = cases.parse_when(args.next_action_at) if args.next_action_at else None
        reason = args.wait_reason if args.wait_reason is not None else (c.wait_reason if nxt is None else "")
        stage = args.stage or c.stage
        waiting = args.waiting_on if args.waiting_on is not None else c.waiting_on
        nxt, capped = cases.cap_schedule(nxt, waiting, reason, c.id)
        if stage == "awaiting" and (not waiting or not (nxt or c.next_action_at)):
            raise ToolError("awaiting needs waiting_on and next_action_at (when you follow up)")
        if stage != "awaiting" and args.waiting_on is None and args.stage:
            waiting = ""
        c.stage, c.waiting_on = stage, waiting
        if nxt:
            c.next_action_at, c.wait_reason = nxt, reason or ""
        elif args.wait_reason is not None:
            c.wait_reason = args.wait_reason
        if args.next_action:
            c.next_action = args.next_action
        if args.deadline_at:
            c.deadline_at = cases.parse_when(args.deadline_at)
        if args.summary:
            c.summary = args.summary
        if args.add_evidence:
            c.evidence = list(c.evidence or []) + [e.model_dump() for e in args.add_evidence]
        if args.value_amount is not None:
            c.value_amount, c.value_currency = args.value_amount, args.value_currency or c.value_currency
        handed = args.owner and args.owner != c.owner_agent_id
        if args.owner:
            c.owner_agent_id = args.owner
        c.idle_wakes = 0
        c.status = cases.derive_status(c.stage, c.waiting_on, c.resolution)
        status, summary, title, stage = c.status, c.summary, c.title, c.stage
        due = c.next_action_at
    decisions.emit_case(args.case_id, ctx.agent_id)
    if handed:
        messaging.send_message(ctx.agent_id, args.owner, f"Case #{args.case_id} is yours now: {title}\n\n{summary}",
                               kind="task", meta={"case_id": args.case_id})
    cases.place_agent(ctx, args.case_id)
    return (f"case #{args.case_id} updated: stage {stage} ({status})"
            + (f", next action due {due.astimezone().strftime('%a %H:%M')}" if due else "") + cases.capped_note(capped))


class ProofItem(BaseModel):
    kind: str = Field(description="file (a workspace path), mail (an inbound email id on a thread of this case) or row ('table:key')")
    ref: str = Field(description="The path, the email id, or table:key")
    quote: str = Field(default="", description="What it shows")


class CloseCaseArgs(BaseModel):
    case_id: int
    resolution: str = Field(description="A resolution code of the case's type, or invalid / duplicate")
    summary: str = Field(description="The outcome in one or two sentences the customer understands")
    evidence: list[ProofItem] = Field(default_factory=list, description="What shows the outcome")
    duplicate_of: int | None = None
    agreed_unit_price: float | None = Field(default=None, description="Price cases closed as negotiated: the unit price "
                                            "the supplier agreed to, in the notice's currency and price unit")
    recovered_amount: float | None = Field(default=None, description="Resolutions that bring money back (proof recovery "
                                           "or notice_and_recovery): the money the supplier's evidence shows coming "
                                           "back (credit, corrected price times quantity, accepted penalty)")
    recovered_currency: str | None = Field(default=None, description="Currency of recovered_amount (default: the case's)")
    recovered_basis: str = Field(default="", description="How recovered_amount follows from the evidence, in one line")


@tool("close_case", "Close a case with a resolution of its type. Resolutions that close by decision need a decision "
      "recorded with record_decision; resolutions that close by evidence need a file, an inbound mail of this case or "
      "a table row that shows it. Resolutions that bring money back close only on the supplier's evidence (after our "
      "notice, if we claimed) and state recovered_amount. Telling someone is never a resolution.", CloseCaseArgs, mutating=True)
async def close_case(ctx: ToolContext, args: CloseCaseArgs) -> str:
    with session() as s:
        c = s.get(Case, args.case_id)
    if c is None:
        raise ToolError(f"no case #{args.case_id}")
    if c.stage == "closed":
        raise ToolError(f"case #{c.id} is already closed ({c.resolution})")
    if c.owner_agent_id and c.owner_agent_id != ctx.agent_id:
        raise ToolError(f"case #{c.id} is owned by {c.owner_agent_id}; only the owner closes it")
    proof = cases.check_proof(c, args.resolution.strip(), {
        "evidence": [e.model_dump() for e in args.evidence], "duplicate_of": args.duplicate_of,
        "recovered": {"amount": args.recovered_amount, "currency": args.recovered_currency,
                      "basis": args.recovered_basis}})
    from app.detect.negotiation import close_saving
    saving = close_saving(c, args.resolution.strip(), args.agreed_unit_price)
    if saving:
        proof = {**proof, "saving": saving}
    with session() as s:
        c = s.get(Case, args.case_id)
        c.stage, c.resolution, c.closing_proof, c.closed_at = "closed", args.resolution.strip(), proof, now()
        c.waiting_on, c.next_action, c.next_action_at = "", "", None
        c.summary = args.summary or c.summary
        c.status = cases.derive_status(c.stage, c.waiting_on, c.resolution)
        value, cur = c.value_amount, c.value_currency
    ctx.emit("case.closed", case_id=args.case_id, resolution=args.resolution.strip(), proof=proof["kind"],
             value_amount=value, value_currency=cur)
    decisions.emit_case(args.case_id, ctx.agent_id)
    cases.place_agent(ctx, args.case_id, closed=True)
    return f"case #{args.case_id} closed: {args.resolution.strip()}"


class ListCasesArgs(BaseModel):
    stage: str | None = Field(default=None, description="Filter by stage")
    open_only: bool = Field(default=True, description="Leave out closed cases")
    mine: bool = Field(default=False, description="Only cases you own")
    type: str | None = None


@tool("list_cases", "List cases with id, type, stage, owner, amount, next action and title.", ListCasesArgs)
async def list_cases(ctx: ToolContext, args: ListCasesArgs) -> str:
    with session() as s:
        q = select(Case).order_by(Case.updated_at.desc()).limit(60)
        if ctx.customer_id:
            q = q.where(Case.customer_id == ctx.customer_id)
        if args.stage:
            q = q.where(Case.stage == args.stage)
        elif args.open_only:
            q = q.where(Case.stage != "closed")
        if args.mine:
            q = q.where(Case.owner_agent_id == ctx.agent_id)
        if args.type:
            q = q.where(Case.type == args.type)
        rows = list(s.scalars(q))
    if not rows:
        return "no cases"
    return "\n".join(f"#{c.id} [{c.type}] {c.stage}{'/' + c.resolution if c.resolution else ''} owner={c.owner_agent_id} "
                     f"{'' if c.value_amount is None else f'{c.value_amount:,.0f} {c.value_currency or ""} '}{c.title}"
                     + (f" | next: {c.next_action[:80]} @ {c.next_action_at.astimezone().strftime('%a %H:%M')}"
                        if c.next_action_at else "") for c in rows)


class GetCaseArgs(BaseModel):
    case_id: int


@tool("get_case", "Read one case in full: how its type ends, stage, next action, evidence, decision requests, mail threads.",
      GetCaseArgs)
async def get_case(ctx: ToolContext, args: GetCaseArgs) -> str:
    with session() as s:
        if s.get(Case, args.case_id) is None:
            raise ToolError(f"no case #{args.case_id}")
    cases.place_agent(ctx, args.case_id)
    return cases.case_card(args.case_id)


class NoArgsCT(BaseModel):
    pass


@tool("list_case_types", "The case types this company handles and how each one ends: resolutions, who decides (by "
      "role), what proves it is done, what to ask the supplier for.", NoArgsCT)
async def list_case_types(ctx: ToolContext, args: NoArgsCT) -> str:
    return "\n".join(cases.type_line(t) for t in cases.list_types(ctx.customer_id)) or "no case types"


class ResolutionDef(BaseModel):
    code: str
    label: str
    proof: str = Field(description="decision | evidence | either")


class ProposeCaseTypeArgs(BaseModel):
    key: str = Field(description="snake_case, generic (no customer, supplier or part names)")
    name: str
    description: str
    resolutions: list[ResolutionDef]
    decider_roles: list[str] = Field(description="Role keys, e.g. buyer, category_lead, quality, head_of_procurement")
    closing_evidence: str
    ask_supplier_for: str = ""


@tool("propose_case_type", "Add a case type when no existing one fits. It is usable at once and reviewed later. Keep it "
      "generic: it should fit any manufacturer.", ProposeCaseTypeArgs, mutating=True)
async def propose_case_type(ctx: ToolContext, args: ProposeCaseTypeArgs) -> str:
    from app.runtime.models import CaseType
    key = args.key.strip().lower()
    if not key.replace("_", "").isalnum():
        raise ToolError("key must be snake_case")
    if not args.resolutions or any(r.proof not in ("decision", "evidence", "either") for r in args.resolutions):
        raise ToolError("give at least one resolution; proof is decision, evidence or either")
    with session() as s:
        if s.get(CaseType, key) is not None:
            raise ToolError(f"type {key!r} exists already")
        s.add(CaseType(key=key, customer_id=ctx.customer_id, name=args.name, description=args.description,
                       resolutions=[r.model_dump() for r in args.resolutions], decider_roles=args.decider_roles,
                       closing_evidence=args.closing_evidence, ask_supplier_for=args.ask_supplier_for,
                       status="proposed", source=ctx.agent_id))
    return f"case type {key} proposed and usable now"


# ---------- decisions: asked by mail, recorded from the reply ----------

class PriceArg(BaseModel):
    part: str = Field(description="The part, as in the case")
    unit_price: float = Field(description="The price per price unit")
    currency: str
    price_unit: float = Field(default=1, description="Units the price is for (1, 100, 1000)")


class OptionArg(BaseModel):
    action: str = Field(description="Something our agents can carry out after the reply, e.g. 'Reject the increase citing clause 7'")
    effect: str = Field(description="What it means in money, days or risk")
    resolution: str = Field(description="The resolution of the case's type this option ends the case with (see "
                            "list_case_types). Every option is an outcome; waiting or reviewing later is not one")
    price_ceiling: PriceArg | None = Field(default=None, description="For a price negotiation: the highest price this "
                                           "option lets us agree to. Offers to the supplier are checked against it")


class RequestDecisionArgs(BaseModel):
    case_id: int
    decider_name: str = Field(description="The person who decides, by name")
    decider_address: str = Field(description="Their email address exactly as in the customer's data or as they wrote to us")
    basis: str = Field(description="Why this person decides: the clause who_decides returns, their own earlier statement "
                       "('this comes to me'), or the org chart. When the position is vacant, say so and why you ask "
                       "the deputy or the exception route. They may redirect you")
    topic: str = Field(description="Short topic for the subject line")
    options: list[OptionArg] = Field(description="One to three options we can carry out; 'Do nothing' is added as the last option")
    do_nothing_effect: str = Field(description="What happens if nobody acts")
    recommended: str = Field(description="Letter of the option you recommend (A, B, ...)")
    why_now: str = Field(description="The deadline and the cost of waiting")
    after_reply: str = Field(description="The concrete next action we take once they answer")
    evidence: list[EvidenceItem] = Field(description="One to three facts with their sources")
    due_at: str = Field(description="By when we need the decision (ISO)")


@tool("request_decision", "Ask one named person at the customer for one decision, by email, in the decision format "
      "(recommendation first, lettered options with effects, what we do after the reply, evidence). The mail is written "
      "for you from these fields. The reply wakes you; record it with record_decision.", RequestDecisionArgs,
      mutating=True)
async def request_decision(ctx: ToolContext, args: RequestDecisionArgs) -> str:
    return await decisions.request(agent_id=ctx.agent_id, case_id=args.case_id, decider_name=args.decider_name,
                                   decider_address=args.decider_address, basis=args.basis, topic=args.topic,
                                   options=[o.model_dump(exclude_none=True) for o in args.options],
                                   do_nothing_effect=args.do_nothing_effect, recommended=args.recommended,
                                   why_now=args.why_now, after_reply=args.after_reply,
                                   evidence=[e.model_dump() for e in args.evidence], due_at=args.due_at)


class RecordDecisionArgs(BaseModel):
    approval_id: int = Field(description="The decision request's number")
    option: str = Field(description="The letter they chose, or 'redirect' if they named someone else who decides")
    email_id: int = Field(description="The id of their reply email (given in the wake message)")
    quote: str = Field(description="Their words, copied exactly from that email")
    price_ceiling: PriceArg | None = Field(default=None, description="Only when the decider named their own highest "
                                           "price in the reply: that figure, which then binds our offers")


@tool("record_decision", "Record the decision a person at the customer made in their reply to a decision request. "
      "Only what they wrote counts: the quote must be in their email.", RecordDecisionArgs, mutating=True)
async def record_decision(ctx: ToolContext, args: RecordDecisionArgs) -> str:
    return decisions.record(agent_id=ctx.agent_id, approval_id=args.approval_id, option=args.option,
                            email_id=args.email_id, quote=args.quote,
                            price_ceiling=args.price_ceiling.model_dump() if args.price_ceiling else None)


# ---------- own schedule ----------

class ContinueLaterArgs(BaseModel):
    minutes: int = Field(ge=1, le=240, description="When to be woken again, in minutes from now (at most 30; more is "
                         "brought forward). Waits on a "
                         "case belong on the case: update_case next_action_at")
    note: str = Field(description="What you will do then; you will be shown this note")


@tool("continue_later", "Wake yourself later for work that is not on a case. Case follow-ups are set on the case "
      "(next_action_at) and wake you by themselves. Replaces your earlier follow-up.", ContinueLaterArgs, mutating=True)
async def continue_later(ctx: ToolContext, args: ContinueLaterArgs) -> str:
    minutes = min(args.minutes, int(cases.MAX_WAIT.total_seconds() // 60))
    messaging.schedule_followup(ctx.agent_id, minutes, args.note)
    return f"You will be woken in {minutes} minutes."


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
                                    "the customer can read (e.g. 'the head of purchasing to confirm whether the renewal is signed, by "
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
