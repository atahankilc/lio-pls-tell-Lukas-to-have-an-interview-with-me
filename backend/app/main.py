"""API entry point: `uv run uvicorn app.main:app --reload --port 8000` (from backend/)."""
import asyncio
import importlib
import inspect
import json
import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select

from app import plugins
from app.core import events
from app.core.db import create_all, session
from app.core.models import (
    Agent,
    AgentVersion,
    Approval,
    Case,
    Customer,
    Event,
    Memory,
    Message,
)
from app.core.tools import all_tools

log = logging.getLogger("app")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

_loaded: list = []
for name in plugins.MODULES:
    try:
        _loaded.append(importlib.import_module(name))
    except ModuleNotFoundError as e:
        if e.name == name or (e.name and name.startswith(e.name)):
            log.info("module %s not present yet, skipped", name)
        else:
            raise


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_all()
    events.bind_loop(asyncio.get_running_loop())
    for m in _loaded:
        fn = getattr(m, "startup", None)
        if fn:
            r = fn()
            if inspect.isawaitable(r):
                await r
    yield
    for m in _loaded:
        fn = getattr(m, "shutdown", None)
        if fn:
            r = fn()
            if inspect.isawaitable(r):
                await r


app = FastAPI(title="Company of agents", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
for m in _loaded:
    if getattr(m, "router", None) is not None:
        app.include_router(m.router)


def agent_dict(a: Agent, full: bool = False) -> dict:
    d = {
        "id": a.id, "name": a.name, "title": a.title, "role": a.role, "tier": a.tier,
        "model": a.model, "effort": a.effort, "status": a.status, "location": a.location,
        "activity": a.activity, "manager_id": a.manager_id, "scope": a.scope,
        "appearance": a.appearance, "version": a.version, "created_by": a.created_by,
        "created_at": a.created_at.isoformat(),
    }
    if full:
        d |= {"system_prompt": a.system_prompt, "tools": a.tools, "duties": a.duties}
    return d


def message_dict(m: Message) -> dict:
    return {"id": m.id, "thread_id": m.thread_id, "from_id": m.from_id, "to_id": m.to_id,
            "kind": m.kind, "body": m.body, "created_at": m.created_at.isoformat()}


@app.get("/api/health")
def health():
    return {"ok": True, "modules": [m.__name__ for m in _loaded], "tools": sorted(all_tools())}


@app.get("/api/agents")
def list_agents(include_fired: bool = False):
    with session() as s:
        q = select(Agent).order_by(Agent.created_at)
        if not include_fired:
            q = q.where(Agent.status != "fired")
        return [agent_dict(a) for a in s.scalars(q)]


@app.get("/api/agents/{agent_id}")
def get_agent(agent_id: str):
    with session() as s:
        a = s.get(Agent, agent_id)
        if not a:
            raise HTTPException(404, "no such agent")
        versions = s.scalars(select(AgentVersion).where(AgentVersion.agent_id == agent_id).order_by(AgentVersion.version)).all()
        memories = s.scalars(select(Memory).where(Memory.agent_id == agent_id).order_by(Memory.created_at.desc()).limit(50)).all()
        recent = s.scalars(select(Event).where(Event.agent_id == agent_id).order_by(Event.id.desc()).limit(50)).all()
        cases = s.scalars(select(Case).where(Case.owner_agent_id == agent_id).order_by(Case.updated_at.desc()).limit(20)).all()
        return agent_dict(a, full=True) | {
            "versions": [{"version": v.version, "reason": v.reason, "changed_by": v.changed_by,
                          "created_at": v.created_at.isoformat(), "snapshot": v.snapshot} for v in versions],
            "memories": [{"id": m.id, "subject": m.subject, "kind": m.kind, "content": m.content,
                          "source": m.source, "created_at": m.created_at.isoformat()} for m in memories],
            "recent_events": [events.event_dict(e) for e in recent],
            "cases": [case_dict(c) for c in cases],
        }


@app.get("/api/agents/{agent_id}/messages")
def agent_messages(agent_id: str, with_id: str | None = None, limit: int = 100):
    """Messages to or from an agent. `with_id=human` gives the chat with the user."""
    with session() as s:
        q = select(Message).where((Message.from_id == agent_id) | (Message.to_id == agent_id))
        if with_id:
            q = q.where((Message.from_id == with_id) | (Message.to_id == with_id))
        rows = s.scalars(q.order_by(Message.id.desc()).limit(limit)).all()
        return [message_dict(m) for m in reversed(rows)]


class ChatIn(BaseModel):
    body: str
    thread_id: str | None = None


@app.post("/api/agents/{agent_id}/chat")
def chat(agent_id: str, body: ChatIn):
    """The user talks to an agent. The reply arrives as a `message.sent` event from the agent to "human"."""
    with session() as s:
        if not s.get(Agent, agent_id):
            raise HTTPException(404, "no such agent")
        m = Message(thread_id=body.thread_id or f"human-{agent_id}-{uuid.uuid4().hex[:8]}",
                    from_id="human", to_id=agent_id, kind="chat", body=body.body)
        s.add(m)
        s.flush()
        d = message_dict(m)
    events.emit("message.sent", agent_id="human", message_id=d["id"], thread_id=d["thread_id"],
                **{"from": "human", "to": agent_id}, kind="chat", preview=body.body[:200])
    return d


def case_dict(c: Case) -> dict:
    return {"id": c.id, "customer_id": c.customer_id, "type": c.type, "title": c.title, "status": c.status,
            "owner_agent_id": c.owner_agent_id, "summary": c.summary, "subject": c.subject, "evidence": c.evidence,
            "value_amount": c.value_amount, "value_currency": c.value_currency,
            "deadline_at": c.deadline_at.isoformat() if c.deadline_at else None,
            "created_at": c.created_at.isoformat(), "updated_at": c.updated_at.isoformat()}


@app.get("/api/cases")
def list_cases(status: str | None = None, limit: int = 200):
    with session() as s:
        q = select(Case).order_by(Case.updated_at.desc()).limit(limit)
        if status:
            q = q.where(Case.status == status)
        return [case_dict(c) for c in s.scalars(q)]


@app.get("/api/approvals")
def list_approvals(status: str | None = "pending"):
    with session() as s:
        q = select(Approval).order_by(Approval.id.desc())
        if status:
            q = q.where(Approval.status == status)
        return [{"id": a.id, "case_id": a.case_id, "requested_by": a.requested_by,
                 "approver": a.decider_name or a.approver, "question": a.topic or a.question, "status": a.status,
                 "answer": a.answer, "recommended": a.recommended or None,
                 "due_at": a.due_at.isoformat() if a.due_at else None,
                 "created_at": a.created_at.isoformat(),
                 "queued_at": a.queued_at.isoformat() if a.queued_at else None,
                 "thread_id": a.mail_thread_id} for a in s.scalars(q)]


@app.get("/api/world")
def world():
    """Static-ish layout info for the 3D scene: who exists besides the agents."""
    with session() as s:
        customers = [{"id": c.id, "name": c.name, "profile": c.profile} for c in s.scalars(select(Customer))]
    places = [{"id": "hq", "kind": "hq", "name": "Headquarters"},
              {"id": "sky", "kind": "sky", "name": "Above"},
              {"id": "archive", "kind": "archive", "name": "Data room"},
              {"id": "road", "kind": "road", "name": "On the road"}]
    places += [{"id": f"customer:{c['id']}", "kind": "customer", "name": c["name"]} for c in customers]
    # Supplier places are learned, not configured: the UI adds a place the first time
    # an event references "supplier:<key>" (see agent.moved and place.discovered).
    with session() as s:
        seen = s.scalars(select(Event).where(Event.type == "place.discovered").order_by(Event.id)).all()
        # One entry per place; a later place.discovered corrects an earlier name or country.
        learned: dict[str, dict] = {}
        for e in seen:
            pid = e.payload.get("place")
            if not pid:
                continue
            entry = learned.setdefault(pid, {"id": pid, "kind": e.payload.get("kind", "supplier"), "name": pid})
            if e.payload.get("name"):
                entry["name"] = e.payload["name"]
            if e.payload.get("country"):
                entry["country"] = e.payload["country"]
        places += list(learned.values())
    return {"customers": customers, "places": places}


@app.get("/api/events")
def list_events(after: int = 0, limit: int = Query(500, le=2000), type: str | None = None):
    with session() as s:
        q = select(Event).where(Event.id > after).order_by(Event.id).limit(limit)
        if type:
            q = q.where(Event.type == type)
        return [events.event_dict(e) for e in s.scalars(q)]


@app.get("/api/events/stream")
async def stream(request: Request, after: int | None = None):
    """Server-sent events. `?after=<id>` replays everything newer first, then goes live."""
    q = events.subscribe()

    async def gen():
        try:
            last = after or 0
            if after is not None:
                with session() as s:
                    for e in s.scalars(select(Event).where(Event.id > after).order_by(Event.id).limit(5000)):
                        d = events.event_dict(e)
                        last = d["id"]
                        yield f"id: {d['id']}\ndata: {json.dumps(d)}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    d = await asyncio.wait_for(q.get(), timeout=15)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if d["id"] <= last:
                    continue
                last = d["id"]
                yield f"id: {d['id']}\ndata: {json.dumps(d)}\n\n"
        finally:
            events.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
