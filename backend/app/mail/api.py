"""Mail routes for the UI."""
from fastapi import APIRouter, HTTPException, Query

from app.mail import service
from app.mail.config import cfg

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
            "inbox": inbox.address if inbox else None, "daily_cap": cfg.daily_cap}
