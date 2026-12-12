from fastapi import APIRouter

router = APIRouter(prefix="/api/overseer", tags=["overseer"])


@router.get("/status")
def status(customer_id: str | None = None) -> dict:
    """Load per owner and supplier, the limits, and the overseer's recent staffing and changes."""
    from sqlalchemy import select

    from app.core.db import session
    from app.management.models import ChangeAttempt
    from app.overseer import clock, staffing
    with session() as s:
        changes = [{"agent_id": c.agent_id, "kind": c.kind, "reason": c.reason, "expected_effect": c.expected_effect,
                    "at": c.created_at.isoformat()}
                   for c in s.scalars(select(ChangeAttempt).where(ChangeAttempt.made_by == clock.OVERSEER_ID)
                                      .order_by(ChangeAttempt.id.desc()).limit(20))]
    return {"load": staffing.company_load(customer_id), "wakes_24h": clock.recent_wakes(), "changes": changes}
