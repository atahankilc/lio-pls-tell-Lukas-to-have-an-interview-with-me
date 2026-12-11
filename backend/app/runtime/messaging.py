"""Messages between agents and between the user and agents.

Sending a message is also how you give an agent work: the scheduler wakes any
active agent that has unread messages.
"""
import uuid

from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Message, now


def send_message(from_id: str, to_id: str, body: str, kind: str = "chat", thread_id: str | None = None,
                 meta: dict | None = None) -> int:
    """from_id / to_id: an agent id, "human" or "system". Returns the message id."""
    with session() as s:
        m = Message(thread_id=thread_id or f"t-{uuid.uuid4().hex[:10]}", from_id=from_id, to_id=to_id, kind=kind,
                    body=body, meta=meta or {})
        s.add(m)
        s.flush()
        mid, tid = m.id, m.thread_id
    events.emit("message.sent", agent_id=from_id if from_id not in ("human", "system") else None, message_id=mid,
                thread_id=tid, **{"from": from_id, "to": to_id}, kind=kind, preview=body[:200])
    return mid


# Messages of these kinds do not wake their recipient; they are read at the next turn.
QUIET_KINDS = ("report",)
# A note an agent leaves for itself, delivered when meta["due"] (ISO time) has passed.
FOLLOWUP = "followup"


def _is_due(m: Message) -> bool:
    if m.kind != FOLLOWUP:
        return True
    due = (m.meta or {}).get("due")
    if not due:
        return True
    from datetime import datetime
    return datetime.fromisoformat(due) <= now()


def schedule_followup(agent_id: str, minutes: int, note: str) -> int:
    """Wake `agent_id` after `minutes` with `note`. Replaces the agent's earlier pending follow-up."""
    from datetime import timedelta
    with session() as s:
        for m in s.scalars(select(Message).where(Message.to_id == agent_id, Message.kind == FOLLOWUP,
                                                 Message.read_at.is_(None))):
            m.read_at = now()
    return send_message("system", agent_id, f"Follow-up you scheduled for yourself: {note}", kind=FOLLOWUP,
                        meta={"due": (now() + timedelta(minutes=minutes)).isoformat()})


def has_wake(agent_id: str) -> bool:
    """True if the agent has an unread message that should wake it now.

    Reports never wake anyone. Neither does anything a direct report sends upward: a manager
    reads it at their next turn (a review task, a due duty, the human). Work that needs the
    manager now arrives as a system task (a draft to review) or as an approval request.
    """
    from app.core.models import Agent
    with session() as s:
        reports = select(Agent.id).where(Agent.manager_id == agent_id)
        if s.scalar(select(Message.id).where(Message.to_id == agent_id, Message.read_at.is_(None),
                                             Message.kind.notin_(QUIET_KINDS + (FOLLOWUP,)),
                                             Message.from_id.notin_(reports)).limit(1)) is not None:
            return True
        return any(_is_due(m) for m in s.scalars(select(Message).where(
            Message.to_id == agent_id, Message.read_at.is_(None), Message.kind == FOLLOWUP)))


def unread(agent_id: str) -> list[Message]:
    with session() as s:
        rows = s.scalars(select(Message).where(Message.to_id == agent_id, Message.read_at.is_(None)).order_by(Message.id))
        return [m for m in rows if _is_due(m)]


def mark_read(message_ids: list[int]) -> None:
    if not message_ids:
        return
    with session() as s:
        for m in s.scalars(select(Message).where(Message.id.in_(message_ids))):
            m.read_at = now()


def thread(thread_id: str, limit: int = 50) -> list[Message]:
    with session() as s:
        rows = s.scalars(select(Message).where(Message.thread_id == thread_id).order_by(Message.id.desc()).limit(limit))
        return list(reversed(list(rows)))
