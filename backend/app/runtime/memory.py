"""Memory: what an agent has learned, and the shared company knowledge base.

Private memory (agent_id set) is what makes an agent senior over time: who to
talk to and how, how a supplier behaves, what a customer's files mean. The
knowledge base (agent_id NULL) is what the whole company should know.

Retrieval is deliberately simple: by subject, by keyword, newest first. Every
turn, an agent's most relevant memories are put into its context (see agent.py).
"""
from sqlalchemy import or_, select

from app.core import events
from app.core.db import session
from app.core.models import Memory

MAX_CONTENT = 2000


def add(agent_id: str | None, subject: str, content: str, kind: str = "fact", source: str = "",
        customer_id: str | None = None, by: str | None = None) -> int:
    """agent_id None writes to the company knowledge base. `by` is who wrote it."""
    content = content.strip()[:MAX_CONTENT]
    subject = subject.strip().lower()[:200]
    with session() as s:
        dup = s.scalars(select(Memory).where(Memory.agent_id.is_(None) if agent_id is None else Memory.agent_id == agent_id,
                                             Memory.subject == subject, Memory.content == content)).first()
        if dup:
            return dup.id
        m = Memory(agent_id=agent_id, customer_id=customer_id, subject=subject, kind=kind, content=content, source=source[:300])
        s.add(m)
        s.flush()
        mid = m.id
    events.emit("memory.added", agent_id=by or agent_id, customer_id=customer_id, memory_id=mid,
                scope="own" if agent_id else "company", subject=subject, preview=content[:160])
    return mid


def search(agent_id: str | None, query: str = "", subject: str | None = None, include_company: bool = True,
           limit: int = 20) -> list[Memory]:
    """Memories visible to an agent: its own, plus the company knowledge base."""
    with session() as s:
        owner = [Memory.agent_id == agent_id] if agent_id else []
        if include_company or not agent_id:
            owner.append(Memory.agent_id.is_(None))
        q = select(Memory).where(or_(*owner))
        if subject:
            q = q.where(Memory.subject.ilike(f"%{subject.strip().lower()}%"))
        words = [w for w in query.lower().split() if len(w) > 2][:8]
        if words:
            q = q.where(or_(*[Memory.content.ilike(f"%{w}%") | Memory.subject.ilike(f"%{w}%") for w in words]))
        return list(s.scalars(q.order_by(Memory.created_at.desc()).limit(limit)))


def forget(memory_id: int, agent_id: str) -> bool:
    """An agent may delete its own memories (to correct something it learned wrong)."""
    with session() as s:
        m = s.get(Memory, memory_id)
        if m is None or m.agent_id != agent_id:
            return False
        s.delete(m)
        return True


def briefing(agent_id: str, own_limit: int = 40, company_limit: int = 25) -> str:
    """The memory block put into an agent's context at the start of a turn."""
    with session() as s:
        own = list(s.scalars(select(Memory).where(Memory.agent_id == agent_id).order_by(Memory.created_at.desc()).limit(own_limit)))
        kb = list(s.scalars(select(Memory).where(Memory.agent_id.is_(None)).order_by(Memory.created_at.desc()).limit(company_limit)))

    def fmt(rows):
        return "\n".join(f"- [{m.subject}] {m.content}" + (f" (source: {m.source})" if m.source else "") for m in reversed(rows))

    parts = []
    if own:
        parts.append("## What you remember\n" + fmt(own))
    if kb:
        parts.append("## Company knowledge base\n" + fmt(kb))
    if not parts:
        return "## Memory\nYou have no memories yet. You are new here. Write down what you learn."
    return "\n\n".join(parts)
