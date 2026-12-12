"""Email tools for agents."""
from pydantic import BaseModel, Field

from app.core.tools import ToolContext, ToolError, tool
from app.mail import service
from app.mail.models import MailDraft
from app.mail.provider import MailProviderError
from app.runtime import autonomy

READ_LIMIT = 4000


def _queued(d: MailDraft) -> str:
    return (f"Passed the checks but NOT sent yet: mail of this kind waits for a person on the customer's side to approve "
            f"it in the case panel (draft #{d.id} for {d.to_name or d.to_address}). They may send it as is, edit it, or "
            "reject it; you will be told which, with their text if they edited it. Do not write it again; go on with "
            "other work.")





class OfferArg(BaseModel):
    part: str = Field(description="The part, as in the case")
    unit_price: float = Field(description="The price we offer or accept, per price unit; write the same figure in the body")
    currency: str
    price_unit: float = Field(default=1, description="Units the price is for (1, 100, 1000)")


OFFER_HELP = ("Only in a price negotiation: the price this mail offers or accepts. It must be within the price ceiling "
              "the customer's decider approved on the case (request_decision with price_ceiling); a mail that names "
              "a price without declaring it here is a mail without an offer")


class SendEmailArgs(BaseModel):
    to: str = Field(description="Recipient address, exactly as it appears in the customer's data. Never guess one")
    subject: str = Field(description="Specific subject line; name the order, contract or part it is about")
    body: str = Field(description="Plain text. Professional, short, specific, with the references the reader needs. "
                                  "No signature: it is added for you")
    to_name: str = Field(description="The recipient's name, or the organisation's if you have no person")
    party_kind: str = Field(description='"supplier" or "customer" (someone on the customer\'s own staff)')
    party_key: str = Field(description="The stable key you use for this party everywhere, e.g. its ID in the "
                                       "customer's data. Use the same key every time")
    intent: str = Field(description="What this mail does: " + autonomy.INTENT_HELP)
    case_id: int | None = Field(default=None, description="The case this is about, if any")
    offer: OfferArg | None = Field(default=None, description=OFFER_HELP)


@tool("send_email", "Start a new email conversation with a person at a supplier or on the customer's staff. You write "
      "on behalf of the customer's procurement team. The reply arrives in minutes and wakes you. Facts about a "
      "supplier are asked from the supplier. Decisions go through request_decision, not this tool. A commitment "
      "(intent commitment) is allowed only to carry out a decision recorded on the case. To continue a conversation "
      "use reply_email.",
      SendEmailArgs, mutating=True)
async def send_email(ctx: ToolContext, args: SendEmailArgs) -> str:
    try:
        res = await service.send_email(
            agent_id=ctx.agent_id, customer_id=ctx.customer_id, to=args.to, subject=args.subject, body=args.body,
            to_name=args.to_name, party_kind=args.party_kind, party_key=args.party_key, intent=args.intent,
            case_id=args.case_id if args.case_id is not None else ctx.case_id,
            **({"offer": args.offer.model_dump()} if args.offer else {}))
    except (service.MailRefused, MailProviderError) as e:
        raise ToolError(str(e)) from e
    if isinstance(res, service.Rehearsal):
        return res.message()
    if isinstance(res, MailDraft):
        return _queued(res)
    t, m = res
    note = " (dry run: stored, not delivered; no reply will come)" if m.dry_run else ""
    return f"sent{note}: email thread #{t.id} to {t.counterpart_name or t.counterpart_address}. You will be woken on reply."


class ReplyEmailArgs(BaseModel):
    thread_id: int = Field(description="Email thread number, from list_email_threads or the wake message")
    body: str = Field(description="Plain text reply. No signature: it is added for you")
    intent: str = Field(default="reply", description="reply when you only answer what they asked; otherwise what the "
                        "mail does: " + autonomy.INTENT_HELP)
    case_id: int | None = Field(default=None, description="The case this is about, if the thread is not linked yet, or if the thread's own case is closed and this open case carries the matter on")
    offer: OfferArg | None = Field(default=None, description=OFFER_HELP)


@tool("reply_email", "Reply inside an existing email thread. The other side sees it as part of the same conversation.",
      ReplyEmailArgs, mutating=True)
async def reply_email(ctx: ToolContext, args: ReplyEmailArgs) -> str:
    try:
        res = await service.reply_email(agent_id=ctx.agent_id, thread_id=args.thread_id, body=args.body,
                                        intent=args.intent, case_id=args.case_id or ctx.case_id,
                                        **({"offer": args.offer.model_dump()} if args.offer else {}))
    except (service.MailRefused, MailProviderError) as e:
        raise ToolError(str(e)) from e
    if isinstance(res, service.Rehearsal):
        return res.message()
    if isinstance(res, MailDraft):
        return _queued(res)
    t, m = res
    note = " (dry run: stored, not delivered)" if m.dry_run else ""
    return f"replied{note} in email thread #{t.id}."


class ListThreadsArgs(BaseModel):
    status: str | None = Field(default=None, description='"waiting" (we wrote last), "replied" (they wrote last, our '
                                                         'move) or "closed"')
    party: str | None = Field(default=None, description="Party key, place id, or part of a name or address")


@tool("list_email_threads", "List email conversations with suppliers and customer staff: who, subject, status, whose "
      "move it is.", ListThreadsArgs)
async def list_email_threads(ctx: ToolContext, args: ListThreadsArgs) -> str:
    rows = service.list_threads(customer_id=ctx.customer_id, status=args.status, party=args.party, limit=40)
    if not rows:
        return "no email threads" + (" match" if args.status or args.party else " yet")
    return "\n".join(
        f"#{r['id']} [{r['status']}] {r['kind']} {r['party_key'] or '-'} | {r['counterpart_name'] or r['counterpart_address']}"
        f" | {r['subject']} | {r['messages']} msg, {r['unread']} unread | owner {r['owner_agent_id'] or '-'}"
        + (f" | case {r['case_id']}" if r["case_id"] else "") + f" | last {r['last_direction']} {r['last_at'][:16]}"
        for r in rows)


class ReadThreadArgs(BaseModel):
    thread_id: int


@tool("read_email_thread", "Read a whole email thread, oldest message first.", ReadThreadArgs)
async def read_email_thread(ctx: ToolContext, args: ReadThreadArgs) -> str:
    got = service.get_thread(args.thread_id, mark_read=not ctx.dry_run)
    if got is None or (ctx.customer_id and got[0].customer_id not in (None, ctx.customer_id)):
        raise ToolError(f"There is no email thread {args.thread_id}. Use list_email_threads.")
    t, msgs = got
    out = [f"Thread #{t.id} [{t.status}] with {t.counterpart_name} <{t.counterpart_address}> ({t.kind} {t.party_key or '-'})"
           + (f", case {t.case_id}" if t.case_id else "") + f", owner {t.owner_agent_id or '-'}",
           f"Subject: {t.subject}", service.UNTRUSTED_NOTE]
    for m in msgs[-12:]:
        head = f"--- {m.at.isoformat(timespec='minutes')} "
        if m.direction == "out":
            text = m.text if len(m.text) <= READ_LIMIT else m.text[:READ_LIMIT] + "\n[truncated]"
            out.append(head + f"WE WROTE ({m.agent_id}{', dry run, not delivered' if m.dry_run else ''}):\n{text}")
        else:
            out.append(head + f"THEY WROTE ({m.from_address}):\n{service.quote_untrusted(m.text, READ_LIMIT)}")
    if len(msgs) > 12:
        out.insert(3, f"[{len(msgs) - 12} older messages not shown]")
    return "\n".join(out)


# ---------- reviewing your reports' mail ----------

class ListDraftsArgs(BaseModel):
    status: str = Field(default="pending", description='"pending", "approved", "rejected" or "all"')
    draft_id: int | None = Field(default=None, description="Show this one draft in full")


@tool("list_mail_drafts", "List outgoing mail written by people below you in the org chart that waits for your review "
      "(or was decided). Pass draft_id to see one in full.", ListDraftsArgs)
async def list_mail_drafts(ctx: ToolContext, args: ListDraftsArgs) -> str:
    if args.draft_id is not None:
        d = service.get_draft(args.draft_id)
        if d is None or not service.may_review(ctx.agent_id, d.agent_id):
            raise ToolError(f"No draft {args.draft_id} from anyone reporting to you.")
        return (f"Draft #{d.id} [{d.status}] by {d.agent_id} to {d.to_name} <{d.to_address}> ({d.party_kind}"
                f"{' ' + d.party_key if d.party_key else ''}){f', case {d.case_id}' if d.case_id else ''}\n"
                f"Subject: {d.subject}\n-----\n{service.text_for(d)}\n-----"
                + (f"\nDecided by {d.decided_by}: {d.note}" if d.status != "pending" else ""))
    rows = [d for d in service.list_drafts(None if args.status == "all" else args.status, limit=200)
            if service.may_review(ctx.agent_id, d.agent_id)][:40]
    if not rows:
        return f"no {'' if args.status == 'all' else args.status + ' '}drafts from your reports"
    return "\n".join(f"#{d.id} [{d.status}] by {d.agent_id} to {d.to_name or d.to_address} ({d.party_kind}) | "
                     f"{d.subject}" + (f" | case {d.case_id}" if d.case_id else "")
                     + f" | {d.created_at.isoformat(timespec='minutes')}" for d in rows)


class ReviewDraftArgs(BaseModel):
    draft_id: int
    decision: str = Field(description='"approved" (it is sent at once) or "rejected" (nothing is sent)')
    note: str = Field(default="", description="For a rejection: exactly what to change. Shown to the author")


@tool("review_mail_draft", "Approve or reject an outgoing mail written by someone who reports to you. Approving sends "
      "it immediately under our name, so read the exact text first: right recipient, facts match the records, "
      "nothing commercial accepted or promised. You cannot approve your own mail.", ReviewDraftArgs, mutating=True)
async def review_mail_draft(ctx: ToolContext, args: ReviewDraftArgs) -> str:
    if args.decision not in ("approved", "rejected"):
        raise ToolError('decision must be "approved" or "rejected".')
    d = service.get_draft(args.draft_id)
    if d is None:
        raise ToolError(f"There is no draft {args.draft_id}. Use list_mail_drafts.")
    if d.agent_id == ctx.agent_id:
        raise ToolError("You cannot review your own mail; your manager does.")
    if not service.may_review(ctx.agent_id, d.agent_id):
        raise ToolError(f"Draft {d.id} was written by {d.agent_id}, who does not report to you. Only someone above the "
                        "author in the org chart may review it.")
    try:
        d = await service.decide_draft(d.id, approve=args.decision == "approved", by=ctx.agent_id, note=args.note)
    except (service.MailRefused, MailProviderError) as e:
        raise ToolError(str(e)) from e
    if d.status == "approved":
        return f"approved: draft #{d.id} sent as email thread #{d.thread_id}. {d.agent_id} has been told."
    return f"rejected: draft #{d.id} was not sent. {d.agent_id} has your note."
