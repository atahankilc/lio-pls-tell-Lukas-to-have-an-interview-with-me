"""Email tools for agents."""
from pydantic import BaseModel, Field

from app.core.tools import ToolContext, ToolError, tool
from app.mail import service
from app.mail.models import MailDraft
from app.mail.provider import MailProviderError

READ_LIMIT = 4000


def _queued(d: MailDraft) -> str:
    return (f"NOT sent yet: stored as draft #{d.id} for {d.to_name or d.to_address}. A human reviews outgoing mail; "
            "you will be told when it is approved and sent, or rejected. Do not write it again; go on with other work.")


class SendEmailArgs(BaseModel):
    to: str = Field(description="Recipient address, exactly as it appears in the customer's data. Never guess one")
    subject: str = Field(description="Specific subject line; name the order, contract or part it is about")
    body: str = Field(description="Plain text. Professional, short, specific, with the references the reader needs. "
                                  "No signature: it is added for you")
    to_name: str = Field(description="The recipient's name, or the organisation's if you have no person")
    party_kind: str = Field(description='"supplier" or "customer" (someone on the customer\'s own staff)')
    party_key: str = Field(description="The stable key you use for this party everywhere, e.g. its ID in the "
                                       "customer's data. Use the same key every time")
    case_id: int | None = Field(default=None, description="The case this is about, if any")


@tool("send_email", "Start a new email conversation with a person at a supplier or on the customer's staff. You write "
      "on behalf of the customer's procurement team. The reply arrives later and wakes you. To continue an existing "
      "conversation use reply_email instead. Never use email to approve or accept anything commercial.",
      SendEmailArgs, mutating=True)
async def send_email(ctx: ToolContext, args: SendEmailArgs) -> str:
    try:
        res = await service.send_email(
            agent_id=ctx.agent_id, customer_id=ctx.customer_id, to=args.to, subject=args.subject, body=args.body,
            to_name=args.to_name, party_kind=args.party_kind, party_key=args.party_key,
            case_id=args.case_id if args.case_id is not None else ctx.case_id)
    except (service.MailRefused, MailProviderError) as e:
        raise ToolError(str(e)) from e
    if isinstance(res, MailDraft):
        return _queued(res)
    t, m = res
    note = " (dry run: stored, not delivered; no reply will come)" if m.dry_run else ""
    return f"sent{note}: email thread #{t.id} to {t.counterpart_name or t.counterpart_address}. You will be woken on reply."


class ReplyEmailArgs(BaseModel):
    thread_id: int = Field(description="Email thread number, from list_email_threads or the wake message")
    body: str = Field(description="Plain text reply. No signature: it is added for you")


@tool("reply_email", "Reply inside an existing email thread. The other side sees it as part of the same conversation.",
      ReplyEmailArgs, mutating=True)
async def reply_email(ctx: ToolContext, args: ReplyEmailArgs) -> str:
    try:
        res = await service.reply_email(agent_id=ctx.agent_id, thread_id=args.thread_id, body=args.body)
    except (service.MailRefused, MailProviderError) as e:
        raise ToolError(str(e)) from e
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
