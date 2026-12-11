"""Outgoing-mail numbers for delegation decisions: how an author's drafts fared under review,
how a manager handles the drafts it reviews, and the author's effective autonomy.

The mail module is optional: without it, every function returns an empty answer."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent


def effective_autonomy(agent: Agent) -> dict:
    """{"autonomy": "send" | "review", "source": "explicit override" | "tier default (<tier>)"}."""
    explicit = str((agent.scope or {}).get("mail_autonomy", "")).strip().lower()
    try:
        from app.mail.service import mail_autonomy

        value = mail_autonomy(agent)
    except ImportError:
        value = explicit if explicit in ("send", "review") else ("send" if agent.tier == "senior" else "review")
    source = "explicit override (scope.mail_autonomy)" if explicit in ("send", "review") else f"tier default ({agent.tier})"
    return {"autonomy": value, "source": source}


def _reviewer(agent_id: str) -> str | None:
    try:
        from app.mail.service import reviewer_for

        return reviewer_for(agent_id)
    except ImportError:
        return None


def mail_stats(agent_id: str, since: datetime, until: datetime | None = None) -> dict:
    with session() as s:
        agent = s.get(Agent, agent_id)
    if agent is None:
        return {}
    out: dict = {**effective_autonomy(agent), "reviewer": _reviewer(agent_id) or "founder (human)"}
    try:
        from app.mail.models import MailDraft, MailMessage
    except ImportError:
        return out | {"note": "mail module not installed"}

    def in_window(col):
        return [col >= since, *([col < until] if until else [])]

    with session() as s:
        mine = list(s.scalars(select(MailDraft).where(MailDraft.agent_id == agent_id, *in_window(MailDraft.created_at))))
        sent = s.scalar(select(MailMessage.id).where(MailMessage.agent_id == agent_id, MailMessage.direction == "out",
                                                     *in_window(MailMessage.at)).limit(1)) is not None
        sent_n = len(list(s.scalars(select(MailMessage.id).where(
            MailMessage.agent_id == agent_id, MailMessage.direction == "out", *in_window(MailMessage.at))))) if sent else 0
        decided = list(s.scalars(select(MailDraft).where(MailDraft.decided_by == agent_id, MailDraft.decided_at.is_not(None),
                                                         *in_window(MailDraft.decided_at))))
        pending_all = list(s.scalars(select(MailDraft).where(MailDraft.status == "pending")))
    counts = {k: sum(1 for d in mine if d.status == k) for k in ("pending", "approved", "rejected")}
    closed = counts["approved"] + counts["rejected"]
    out["as_author"] = {"drafts": len(mine), **counts,
                        "approval_rate": round(counts["approved"] / closed, 3) if closed else None,
                        "emails_sent": sent_n,
                        "recent_rejections": [{"draft_id": d.id, "subject": d.subject[:120], "note": (d.note or "")[:300]}
                                              for d in sorted(mine, key=lambda d: d.id, reverse=True)
                                              if d.status == "rejected"][:3]}
    waits = sorted((d.decided_at - d.created_at).total_seconds() / 60 for d in decided if d.created_at and d.decided_at)
    waiting_now = [d for d in pending_all if _reviewer(d.agent_id) == agent_id] if pending_all else []
    if decided or waiting_now:
        out["as_reviewer"] = {"decided": len(decided),
                              "approved": sum(1 for d in decided if d.status == "approved"),
                              "rejected": sum(1 for d in decided if d.status == "rejected"),
                              "wait_avg_minutes": round(sum(waits) / len(waits), 1) if waits else None,
                              "wait_median_minutes": round(waits[len(waits) // 2], 1) if waits else None,
                              "waiting_on_it_now": len(waiting_now)}
    return out
