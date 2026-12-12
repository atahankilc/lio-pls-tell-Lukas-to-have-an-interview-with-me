"""Mail routes for the UI."""
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.mail import service
from app.mail.config import cfg
from app.mail.provider import MailProviderError

router = APIRouter(prefix="/api/mail", tags=["mail"])


@router.get("/threads")
def threads(customer_id: str | None = None, status: str | None = None, party: str | None = None,
            limit: int = Query(100, le=500)):
    return service.list_threads(customer_id=customer_id, status=status, party=party, limit=limit)


@router.get("/threads/{thread_id}")
def thread(thread_id: int):
    got = service.get_thread(thread_id)
    if got is None:
        raise HTTPException(404, "no such thread")
    t, msgs = got
    return service.thread_dict(t) | {"messages": [service.message_dict(m) for m in msgs]}


@router.get("/status")
def status():
    inbox = service.inbox_for(None)
    return {"dry_run": cfg.dry_run, "provider_ready": service.get_provider() is not None,
            "inbox": inbox.address if inbox else None, "daily_cap": cfg.daily_cap,
            "require_approval": cfg.require_approval, "pending_drafts": len(service.list_drafts("pending"))}


@router.get("/drafts")
def drafts(status: str | None = "pending", limit: int = Query(100, le=500)):
    """Outgoing mail waiting for a human. `status=` (empty) lists all."""
    return [service.draft_dict(d) for d in service.list_drafts(status or None, limit)]


@router.get("/drafts/{draft_id}")
def draft(draft_id: int):
    d = service.get_draft(draft_id)
    if d is None:
        raise HTTPException(404, "no such draft")
    return service.draft_dict(d)


class Decision(BaseModel):
    status: str  # approved | rejected
    note: str = ""
    by: str = "human"
    subject: str | None = None  # D-054: the person's edit; what goes out instead of the agent's text
    body: str | None = None
    reason: str = ""  # wrong_facts | wrong_person | commits_too_much | tone | not_needed | polish | other


@router.post("/drafts/{draft_id}/decide")
async def decide(draft_id: int, body: Decision):
    """Approve (the mail is sent now) or reject a draft."""
    if body.status not in ("approved", "rejected"):
        raise HTTPException(422, "status must be approved or rejected")
    if service.get_draft(draft_id) is None:
        raise HTTPException(404, "no such draft")
    try:
        d = await service.decide_draft(draft_id, approve=body.status == "approved", by=body.by, note=body.note,
                                       subject=body.subject, body=body.body, reason=body.reason)
    except service.MailRefused as e:
        raise HTTPException(409, str(e)) from e
    except MailProviderError as e:
        raise HTTPException(502, str(e)) from e
    return service.draft_dict(d)
