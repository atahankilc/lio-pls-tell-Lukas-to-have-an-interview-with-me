"""DEV ONLY. A fake world for building the frontend before the real agents exist.

Active only when MOCK_WORLD=1, and `make mock` points it at the separate
`company_mock` database, so nothing here ever mixes with a real run. It plays a
looping script that exercises every event type in docs/architecture.md.
All names and content in this file are invented.
"""
import asyncio
import logging
import random

from sqlalchemy import delete

from app.core import events
from app.core.config import settings
from app.core.db import session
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

log = logging.getLogger("mock_world")
_task: asyncio.Task | None = None

CAST = [
    dict(id="ceo", name="Ada", title="Chief Executive", role="ceo", tier="senior", location="sky",
         appearance={"accessory": "halo", "color": "#f5c542"}),
    dict(id="analyst-1", name="Bo", title="Data Analyst", role="data_analyst", tier="mid", manager_id="ceo",
         appearance={"accessory": "glasses", "color": "#6aa9ff"}),
    dict(id="contracts-1", name="Cy", title="Contract Specialist", role="contract_analyst", tier="senior",
         manager_id="ceo", appearance={"accessory": "monocle", "color": "#b784f7"}),
]
HIRES = [
    dict(id="relations-1", name="Di", title="Supplier Relations", role="supplier_relations", tier="mid",
         manager_id="ceo", appearance={"accessory": "headset", "color": "#5fd3a2"}),
    dict(id="chaser-1", name="Eli", title="Delivery Chaser", role="supplier_chaser", tier="junior",
         manager_id="relations-1", appearance={"accessory": "cap", "color": "#ff8a5c"}),
]
SUPPLIERS = [("supplier:northwind", "Northwind Castings"), ("supplier:blue-harbor", "Blue Harbor Electronics"),
             ("supplier:papierwerk", "Papierwerk Packaging")]


def _mk_agent(spec: dict, by: str = "system") -> dict:
    with session() as s:
        a = Agent(system_prompt="(mock)", tools=[], duties=[], scope={"customer": "demo"}, created_by=by,
                  **{"location": "hq", **spec})
        s.add(a)
        s.add(AgentVersion(agent_id=a.id, version=1, snapshot={"tier": a.tier}, reason="hired", changed_by=by))
        s.flush()
        return {"id": a.id, "name": a.name, "title": a.title, "role": a.role, "tier": a.tier,
                "location": a.location, "manager_id": a.manager_id, "appearance": a.appearance, "status": "active",
                "activity": "", "version": 1}


def _reset() -> None:
    with session() as s:
        for t in (Event, Message, Memory, Approval, Case, AgentVersion, Agent, Customer):
            s.execute(delete(t))
        s.add(Customer(id="demo", name="Demo Manufacturing GmbH", workspace_path="(mock)"))


def _msg(frm: str, to: str, body: str, thread: str = "t-mock") -> None:
    with session() as s:
        m = Message(thread_id=thread, from_id=frm, to_id=to, body=body)
        s.add(m)
        s.flush()
        mid = m.id
    events.emit("message.sent", agent_id=frm, message_id=mid, thread_id=thread,
                **{"from": frm, "to": to}, kind="chat", preview=body[:200])


async def _turn(agent: str, activity: str, location: str, tool: str | None = None, secs: float = 2.5) -> None:
    events.emit("agent.turn_started", agent_id=agent, trigger="duty")
    events.set_agent_state(agent, location=location, activity=activity)
    if tool:
        events.emit("tool.called", agent_id=agent, tool=tool, args_preview="{...}")
        await asyncio.sleep(secs / 2)
        events.emit("tool.finished", agent_id=agent, tool=tool, ok=True, result_preview="ok")
    await asyncio.sleep(secs / 2)
    events.emit("agent.turn_finished", agent_id=agent, status="ok", cost_usd=round(random.uniform(0.002, 0.08), 4),
                input_tokens=random.randint(800, 9000), output_tokens=random.randint(100, 900),
                trace_id=None, trace_url=None)
    events.set_agent_state(agent, activity="")


async def _script() -> None:
    while True:
        _reset()
        await asyncio.sleep(1)
        for spec in CAST:
            a = _mk_agent(spec)
            events.emit("agent.hired", agent_id=a["id"], agent=a, by="system", reason="founding team")
            await asyncio.sleep(1.2)

        await _turn("analyst-1", "Reading the customer's order history", "archive", tool="sql")
        with session() as s:
            m = Memory(agent_id="analyst-1", customer_id="demo", subject="customer:demo",
                       content="Two order exports with different layouts; join on order number.", source="(mock)")
            s.add(m)
            s.flush()
            mid = m.id
        events.emit("memory.added", agent_id="analyst-1", memory_id=mid, scope="own", subject="customer:demo",
                    preview="Two order exports with different layouts")
        _msg("analyst-1", "contracts-1", "Prices on recent orders look higher than the price list. Can you check the contract?")
        await _turn("contracts-1", "Reading a framework contract", "archive", tool="read_document")

        place, pname = SUPPLIERS[0]
        events.emit("place.discovered", agent_id="contracts-1", place=place, kind="supplier", name=pname)
        with session() as s:
            c = Case(customer_id="demo", type="price_above_contract", title=f"{pname}: paid above contract price",
                     owner_agent_id="contracts-1", summary="Increase applied without the written agreement the contract requires.",
                     value_amount=48200.0, value_currency="EUR", created_by="contracts-1")
            s.add(c)
            s.flush()
            cid = c.id
        events.emit("case.opened", agent_id="contracts-1", customer_id="demo", case_id=cid, case_type="price_above_contract",
                    title=f"{pname}: paid above contract price", value_amount=48200.0, value_currency="EUR")
        _msg("contracts-1", "ceo", "Found a contract breach worth about EUR 48k. Nobody here handles supplier email.")

        await _turn("ceo", "Reviewing the team", "sky", tool="team_performance")
        events.emit("review.completed", agent_id="ceo", subject_agent="contracts-1", verdict="strong",
                    metrics={"cases": 1, "cost_usd": 0.41, "accuracy": 0.94},
                    decision="Hire a supplier relations agent to act on findings.")
        a = _mk_agent(HIRES[0], by="ceo")
        events.emit("agent.hired", agent_id=a["id"], agent=a, by="ceo",
                    reason="Findings need someone who writes to suppliers.")
        await asyncio.sleep(2)
        _msg("ceo", "relations-1", f"Welcome. Take case {cid} and dispute the increase with the supplier.")

        events.set_agent_state("relations-1", location="road", activity=f"Heading to {pname}")
        await asyncio.sleep(2)
        events.set_agent_state("relations-1", location=place, activity="Writing to the supplier")
        events.emit("email.sent", agent_id="relations-1", customer_id="demo", email_id=1, thread_id="e-1", party=place,
                    to_name="Sales Manager", to_kind="supplier", subject="Price deviation against framework contract",
                    preview="Our contract requires written agreement before any price change...")
        with session() as s:
            c = s.get(Case, cid)
            c.status = "waiting_supplier"
        events.emit("case.updated", agent_id="relations-1", customer_id="demo", case_id=cid, status="waiting_supplier",
                    summary="Dispute sent.")
        await asyncio.sleep(4)
        events.emit("email.received", agent_id="relations-1", customer_id="demo", email_id=2, thread_id="e-1", party=place,
                    from_name="Sales Manager", from_kind="supplier", subject="Re: Price deviation against framework contract",
                    preview="We can return to the contract price from the next order and credit the difference...")
        await _turn("relations-1", "Reading the supplier's reply", place)

        events.set_agent_state("relations-1", location="customer:demo", activity="Asking the customer to approve")
        with session() as s:
            ap = Approval(case_id=cid, requested_by="relations-1", approver="Head of Procurement",
                          question="Accept a credit note for the difference and contract price from the next order?")
            s.add(ap)
            s.flush()
            apid = ap.id
        events.emit("approval.requested", agent_id="relations-1", customer_id="demo", approval_id=apid, case_id=cid,
                    approver="Head of Procurement", question="Accept a credit note for the difference?")
        await asyncio.sleep(3)
        events.emit("approval.decided", agent_id="relations-1", customer_id="demo", approval_id=apid, case_id=cid,
                    status="approved", answer="Yes, go ahead.")
        events.emit("case.updated", agent_id="relations-1", customer_id="demo", case_id=cid, status="resolved",
                    summary="Supplier credits the difference.")
        events.set_agent_state("relations-1", location="hq", activity="")

        await _turn("ceo", "Checking what each agent costs", "sky", tool="team_performance")
        events.emit("eval.created", agent_id="ceo", name="extraction_accuracy", by="ceo",
                    description="Does the extracted price match the document?")
        events.emit("eval.scored", agent_id="ceo", name="extraction_accuracy", subject_agent="analyst-1", value=0.97, n=40)
        events.emit("review.completed", agent_id="ceo", subject_agent="analyst-1", verdict="overqualified",
                    metrics={"accuracy": 0.97, "cost_usd": 1.9},
                    decision="Same accuracy expected on a cheaper model. Move to junior tier and re-check.")
        with session() as s:
            ag = s.get(Agent, "analyst-1")
            ag.tier, ag.version = "junior", 2
            s.add(AgentVersion(agent_id="analyst-1", version=2, snapshot={"tier": "junior"},
                               reason="Accuracy 0.97 at mid tier; testing junior.", changed_by="ceo"))
        events.emit("agent.updated", agent_id="analyst-1", by="ceo", version=2, changes={"tier": ["mid", "junior"]},
                    reason="Accuracy 0.97 at mid tier; testing junior.")
        events.emit("budget.updated", agent_id=None, spent_usd={"anthropic": 3.42, "openai": 1.10},
                    limit_usd={"anthropic": 100, "openai": 150})

        await _turn("analyst-1", "Checking stock against the production plan", "archive", tool="sql")
        _msg("analyst-1", "ceo", "One packaging part has four days of cover and its order is unconfirmed.")
        a = _mk_agent(HIRES[1], by="ceo")
        events.emit("agent.hired", agent_id=a["id"], agent=a, by="ceo", reason="A shortage risk needs daily chasing.")
        place, pname = SUPPLIERS[2]
        events.emit("place.discovered", agent_id="chaser-1", place=place, kind="supplier", name=pname)
        events.set_agent_state("chaser-1", location="road", activity=f"Heading to {pname}")
        await asyncio.sleep(2)
        events.set_agent_state("chaser-1", location=place, activity="Asking for a delivery confirmation")
        events.emit("email.sent", agent_id="chaser-1", customer_id="demo", email_id=3, thread_id="e-2", party=place,
                    to_name="Key Account Manager", to_kind="supplier", subject="Confirmation for our open order",
                    preview="Could you confirm the delivery date for our open carton order?")
        await asyncio.sleep(4)
        events.emit("agent.fired", agent_id="chaser-1", by="ceo", reason="(mock) demonstrating removal")
        with session() as s:
            s.get(Agent, "chaser-1").status = "fired"
        await asyncio.sleep(6)


def startup() -> None:
    global _task
    if not settings.mock_world:
        return
    if not settings.database_url.endswith("_mock"):
        raise RuntimeError("MOCK_WORLD=1 refuses to run against a database whose name does not end in _mock")
    log.warning("MOCK WORLD ACTIVE: fake agents and events, dev only")
    _task = asyncio.get_running_loop().create_task(_script())
    _task.add_done_callback(lambda t: t.cancelled() or (t.exception() and log.error("mock script died", exc_info=t.exception())))


def shutdown() -> None:
    if _task:
        _task.cancel()
