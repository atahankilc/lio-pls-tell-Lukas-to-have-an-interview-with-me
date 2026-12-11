"""The event stream. Every module reports what happens through `emit()`.

`emit()` is synchronous and safe to call from any thread or from async code. It
stores the event and pushes it to live subscribers (the SSE endpoint).
Event types and payloads are specified in docs/architecture.md. Add a new type
there before emitting it.
"""
import asyncio
from typing import Any

from app.core.db import session
from app.core.models import Agent, Event

_subscribers: set[asyncio.Queue] = set()
_loop: asyncio.AbstractEventLoop | None = None


def bind_loop(loop: asyncio.AbstractEventLoop) -> None:
    global _loop
    _loop = loop


def subscribe() -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue(maxsize=1000)
    _subscribers.add(q)
    return q


def unsubscribe(q: asyncio.Queue) -> None:
    _subscribers.discard(q)


def event_dict(e: Event) -> dict[str, Any]:
    return {
        "id": e.id,
        "ts": e.ts.isoformat(),
        "type": e.type,
        "agent_id": e.agent_id,
        "customer_id": e.customer_id,
        "payload": e.payload,
    }


def _publish(data: dict) -> None:
    for q in list(_subscribers):
        try:
            q.put_nowait(data)
        except asyncio.QueueFull:
            pass  # slow client; it can catch up through GET /api/events?after=


def emit(event_type: str, /, agent_id: str | None = None, customer_id: str | None = None, **payload: Any) -> dict:
    """Record an event and broadcast it. Returns the event as a dict."""
    with session() as s:
        e = Event(type=event_type, agent_id=agent_id, customer_id=customer_id, payload=payload)
        s.add(e)
        s.flush()
        data = event_dict(e)
    if _loop is not None and _loop.is_running():
        _loop.call_soon_threadsafe(_publish, data)
    return data


def set_agent_state(agent_id: str, *, location: str | None = None, activity: str | None = None) -> None:
    """Update where an agent is and what it is doing, and tell the world.

    Call this instead of writing Agent.location / Agent.activity directly.
    """
    with session() as s:
        a = s.get(Agent, agent_id)
        if a is None:
            return
        moved = location is not None and location != a.location
        prev = a.location
        if location is not None:
            a.location = location
        if activity is not None:
            a.activity = activity[:300]
        loc, act = a.location, a.activity
    if moved:
        emit("agent.moved", agent_id=agent_id, **{"from": prev, "to": loc})
    if activity is not None:
        emit("agent.activity", agent_id=agent_id, activity=act, location=loc)
