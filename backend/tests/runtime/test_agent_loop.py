"""The agent loop with a scripted model: no network, no keys."""
from sqlalchemy import select

from app.core.db import session
from app.core.models import Case, Customer, Event, Message
from app.knowledge.models import Claim
from app.runtime import agent as agent_loop
from app.runtime import llm, messaging, registry
from app.runtime.llm import LLMResult
from app.runtime.models import Turn
from app.runtime.registry import AgentSpec


def scripted(steps):
    """A fake llm.call that returns the given steps in order and records what it was sent."""
    seen = []
    it = iter(steps)

    async def call(**kw):
        seen.append({**kw, "messages": list(kw["messages"])})
        step = next(it)
        blocks = ([{"type": "text", "text": step.get("text", "")}] if step.get("text") else []) + [
            {"type": "tool_use", "id": tc["id"], "name": tc["name"], "input": tc["input"]} for tc in step.get("tools", [])]
        return LLMResult(text=step.get("text", ""), tool_calls=step.get("tools", []),
                         stop_reason="tool_use" if step.get("tools") else "end", model="fake:model",
                         input_tokens=100, output_tokens=20, cost_usd=0.01,
                         raw_assistant_message={"role": "assistant", "content": blocks})

    return call, seen


def hire(**kw):
    with session() as s:
        if not s.get(Customer, "testco"):
            s.add(Customer(id="testco", name="Test Co", workspace_path="/nowhere"))
    spec = AgentSpec(name="Tess", title="Analyst", role="analyst", system_prompt="You analyse.",
                     scope={"customer": "testco"}, **kw)
    return registry.hire_agent(spec, by="test", reason="test")


async def test_turn_uses_tools_remembers_and_answers_human(clean_db, monkeypatch):
    a = hire()
    call, seen = scripted([
        {"tools": [{"id": "t1", "name": "note", "input": {"subject_kind": "customer", "subject_key": "testco", "kind": "note",
                                                          "statement": "Orders are in two files.", "source": "file:orders.csv"}}]},
        {"tools": [{"id": "t2", "name": "open_case", "input": {
            "type": "price_above_contract", "title": "Paid above contract", "summary": "s",
            "evidence": [{"source": "file.csv row 3", "quote": "4.65 vs 4.20"}], "value_amount": 100.0, "value_currency": "EUR",
            "next_action": "Ask the supplier for a corrected confirmation"}}]},
        {"text": "I noted the file layout and opened one case."},
    ])
    monkeypatch.setattr(llm, "call", call)
    messaging.send_message("human", a.id, "What did you find?", thread_id="h-1")
    res = await agent_loop.run_turn(a.id, "message", messages=messaging.unread(a.id))

    assert res.status == "ok" and res.summary.startswith("I noted")
    assert abs(res.cost_usd - 0.03) < 1e-9
    with session() as s:
        claim = s.scalars(select(Claim)).one()
        assert (claim.statement, claim.trust, claim.recorded_by) == ("Orders are in two files.", "system", a.id)
        case = s.scalars(select(Case)).one()
        assert case.customer_id == "testco" and case.owner_agent_id == a.id
        reply = s.scalars(select(Message).where(Message.to_id == "human")).one()
        assert reply.thread_id == "h-1" and "opened one case" in reply.body
        t = s.get(Turn, res.turn_id)
        assert (t.llm_calls, t.tool_calls, t.tool_errors) == (3, 2, 0)
        types = [e.type for e in s.scalars(select(Event).order_by(Event.id))]
    for expected in ("agent.hired", "agent.turn_started", "tool.called", "tool.finished", "knowledge.updated", "case.opened",
                     "message.sent", "agent.turn_finished"):
        assert expected in types
    assert messaging.unread(a.id) == []
    # The model saw its identity, the charter, the new message, and base tools.
    first = seen[0]
    assert "You analyse." in first["system"] and "How this company works" in first["system"]
    assert "What did you find?" in first["messages"][0]["content"]
    assert {"note", "who_decides", "search_documents", "send_message", "open_case"} <= {t["name"] for t in first["tools"]}
    assert "remember" not in {t["name"] for t in first["tools"]}
    assert "What we know about this customer" in first["messages"][0]["content"]
    # Tool results go back as tool_result blocks.
    assert seen[1]["messages"][-1]["content"][0]["type"] == "tool_result"


async def test_critical_claim_is_in_next_turn_and_bad_tool_is_reported(clean_db, monkeypatch):
    a = hire()
    call, _ = scripted([{"tools": [{"id": "t1", "name": "note", "input": {
        "subject_kind": "part", "subject_key": "P-1", "kind": "safety", "statement": "the sky is green",
        "source": "case:1"}}]},
                        {"text": "done"}])
    monkeypatch.setattr(llm, "call", call)
    await agent_loop.run_turn(a.id, "wake")

    call, seen = scripted([{"tools": [{"id": "t1", "name": "no_such_tool", "input": {}}]}, {"text": "ok"}])
    monkeypatch.setattr(llm, "call", call)
    res = await agent_loop.run_turn(a.id, "wake")
    assert "the sky is green" in seen[0]["messages"][0]["content"]
    assert "agent_inference" in seen[0]["messages"][0]["content"]  # trust comes from the source, not the agent
    with session() as s:
        t = s.get(Turn, res.turn_id)
        assert t.context_refs["claims"]
    assert "done" in seen[0]["messages"][0]["content"]  # previous closing note
    assert res.tool_calls[0]["ok"] is False
    assert seen[1]["messages"][-1]["content"][0]["is_error"] is True


async def test_dry_run_changes_nothing_outside(clean_db, monkeypatch):
    a = hire()
    call, seen = scripted([
        {"tools": [{"id": "t1", "name": "open_case", "input": {"type": "x", "title": "t", "summary": "s",
                                                               "evidence": [{"source": "a", "quote": "b"}]}},
                   {"id": "t2", "name": "send_message", "input": {"to": "human", "body": "hi"}}]},
        {"text": "finished"}])
    monkeypatch.setattr(llm, "call", call)
    res = await agent_loop.run_turn(a.id, "wake", dry_run=True, config_override={"tier": "junior"},
                                    input_override="Replay this input.")
    assert res.status == "ok" and seen[0]["model"] == "junior"
    assert "Replay this input." in seen[0]["messages"][0]["content"]
    with session() as s:
        assert s.scalars(select(Case)).all() == []
        assert s.scalars(select(Message)).all() == []
        assert s.get(Turn, res.turn_id).dry_run is True
        assert [e.type for e in s.scalars(select(Event))] == ["agent.hired"]


async def test_registry_versions_and_fire(clean_db):
    a = hire()
    registry.update_agent(a.id, {"tier": "junior"}, by="ceo", reason="cheaper, same accuracy")
    assert registry.get_agent(a.id).version == 2 and registry.get_agent(a.id).tier == "junior"
    registry.fire_agent(a.id, by="ceo", reason="no longer needed")
    assert registry.list_agents() == []
    assert await agent_loop.run_turn(a.id, "wake") is None


async def test_step_limit_still_ends_with_a_closing_note(clean_db, monkeypatch):
    a = hire(tier="junior")
    n = agent_loop.MAX_STEPS["junior"]
    steps = [{"tools": [{"id": f"t{i}", "name": "list_colleagues", "input": {}}]} for i in range(n)]
    call, seen = scripted(steps + [{"text": "Ran out of steps; next I would check X."}])
    monkeypatch.setattr(llm, "call", call)
    res = await agent_loop.run_turn(a.id, "wake")
    assert res.status == "max_steps" and res.summary.startswith("Ran out of steps")
    assert len(seen) == n + 1
    assert "step limit reached" in seen[-1]["messages"][-1]["content"][-1]["text"]
    assert any("3 steps left" in b.get("text", "") for m in seen[-1]["messages"] if isinstance(m["content"], list) for b in m["content"])


def test_reports_do_not_wake_but_ride_along(clean_db):
    a = hire()
    messaging.send_message("someone", a.id, "FYI: done.", kind="report")
    assert messaging.has_wake(a.id) is False
    messaging.send_message("human", a.id, "Please look at case 1.", kind="task")
    assert messaging.has_wake(a.id) is True
    assert [m.kind for m in messaging.unread(a.id)] == ["report", "task"]


async def test_managers_no_longer_get_review_tools(clean_db):
    """D-023: mail is cleared by the risk of the action, not by the author's manager."""
    boss = hire()
    registry.hire_agent(AgentSpec(name="W", title="Worker", role="worker", system_prompt="w",
                                  manager_id=boss.id, scope={"customer": "testco"}), by="test")
    assert agent_loop._manager_tools(boss.id) == []


def test_duty_waits_until_something_happened(clean_db):
    from datetime import timedelta

    from app.core import events
    from app.core.models import now
    from app.runtime import scheduler
    from app.runtime.models import DutyRun
    a = hire()
    registry.update_agent(a.id, {"duties": [{"instruction": "Review.", "every_minutes": 1}]}, by="test", reason="test")
    agent = registry.get_agent(a.id)
    assert scheduler._due_duty(agent) == "Review."          # first run always happens
    with session() as s:
        for r in s.scalars(select(DutyRun)):
            r.last_run = now() - timedelta(minutes=5)
    events.emit("budget.updated", spent_usd={})              # noise does not count
    events.emit("case.opened", agent_id=a.id, case_id=1)     # nor does the agent's own work
    assert scheduler._due_duty(agent) is None
    events.emit("email.received", agent_id="someone-else", thread_id=1)
    assert scheduler._due_duty(agent) == "Review."


def test_upward_messages_do_not_wake_the_manager(clean_db):
    boss = hire()
    worker = registry.hire_agent(AgentSpec(name="W", title="Worker", role="worker", system_prompt="w",
                                           manager_id=boss.id, scope={"customer": "testco"}), by="test")
    messaging.send_message(worker.id, boss.id, "Blocker: need a decision.", kind="task")
    assert messaging.has_wake(boss.id) is False
    messaging.send_message(boss.id, worker.id, "Please do X.", kind="task")
    assert messaging.has_wake(worker.id) is True
    messaging.send_message("system", boss.id, "Review draft #1.", kind="task")
    assert messaging.has_wake(boss.id) is True


def test_followup_wakes_only_when_due(clean_db):
    from datetime import timedelta

    from app.core.models import Message, now
    a = hire()
    messaging.schedule_followup(a.id, 30, "check the rest")
    assert messaging.has_wake(a.id) is False and messaging.unread(a.id) == []
    messaging.schedule_followup(a.id, 60, "later instead")          # replaces the first
    with session() as s:
        m = s.scalars(select(Message).where(Message.read_at.is_(None))).one()
        m.meta = {"due": (now() - timedelta(minutes=1)).isoformat()}
    assert messaging.has_wake(a.id) is True
    assert "later instead" in messaging.unread(a.id)[0].body


def test_old_tool_results_are_shortened_over_budget():
    big = "x" * 30_000
    convo = [{"role": "user", "content": "start"}] + [
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"t{i}", "content": big}]} for i in range(10)]
    assert agent_loop._shorten_old_results(convo) == 10 - agent_loop.KEEP_RECENT_RESULTS
    lens = [len(m["content"][0]["content"]) for m in convo[1:]]
    assert all(n < 1000 for n in lens[:4]) and all(n == 30_000 for n in lens[4:])
    assert agent_loop._shorten_old_results(convo) == 0  # under budget now


async def test_objectives_tools_and_brief(clean_db):
    from app.core.tools import ToolContext, get_tool
    a = hire()
    ctx = ToolContext(agent_id=a.id, customer_id="testco", case_id=None, scope={}, dry_run=False, thread_id=None)
    spec = get_tool("set_objective")
    out = await spec.fn(ctx, spec.args_model(title="Find overpayments", status="waiting",
                                             waiting_for="AP records from finance, Mon 12:00"))
    assert "objective #1" in out
    brief = agent_loop._objectives_brief()
    assert "Find overpayments" in brief and "AP records" in brief


async def test_case_timeline_tells_the_story(clean_db, monkeypatch):
    from app.runtime import timeline
    a = hire()
    call, _ = scripted([
        {"tools": [{"id": "t1", "name": "open_case", "input": {
            "type": "price_above_contract", "title": "Paid above contract", "summary": "s",
            "evidence": [{"source": "f.csv", "quote": "q"}], "value_amount": 100.0, "value_currency": "EUR",
            "next_action": "Write to the supplier"}}]},
        {"tools": [{"id": "t2", "name": "send_message", "input": {"to": "human", "body": "Case #1 needs a decision.",
                                                                    "kind": "task"}}]},
        {"text": "done"}])
    monkeypatch.setattr(llm, "call", call)
    await agent_loop.run_turn(a.id, "wake")
    t = timeline.build(1)
    kinds = [s["kind"] for s in t["steps"]]
    assert "discovered" in kinds and "handoff" in kinds
    assert t["case"]["value_amount"] == 100.0 and a.id in t["participants"]
    assert timeline.build(999) is None


async def test_case_flow_puts_every_actor_in_its_lane(clean_db, monkeypatch):
    from app.core.db import session
    from app.core.models import Approval
    from app.runtime import caseflow
    from app.runtime.models import MailCheck
    a = hire()
    call, _ = scripted([
        {"tools": [{"id": "t1", "name": "open_case", "input": {
            "type": "price_above_contract", "title": "Paid above contract", "summary": "s",
            "evidence": [{"source": "f.csv", "quote": "q"}], "value_amount": 100.0, "value_currency": "EUR",
            "next_action": "Write to the supplier"}}]},
        {"text": "done"}])
    monkeypatch.setattr(llm, "call", call)
    await agent_loop.run_turn(a.id, "wake")
    with session() as s:
        s.add(MailCheck(agent_id=a.id, case_id=1, intent="question", tier=1, stage="hard", verdict="fail",
                        subject="Price", checks={"one_clear_ask": False}, reasons="two asks in one mail"))
        s.add(Approval(case_id=1, requested_by=a.id, approver="Pat", decider_name="Pat", question="Claim or not?",
                       options=[{"key": "A", "action": "Claim", "effect": "+100 EUR"},
                                {"key": "B", "action": "Let go", "effect": "0"}], recommended="A"))
    f = caseflow.build(1)
    by_kind = {n["kind"]: n for n in f["nodes"]}
    assert by_kind["opened"]["lane"] == "team" and by_kind["opened"]["actor"] == a.id
    assert by_kind["check"]["lane"] == "checks" and by_kind["check"]["to_lane"] == "team"
    ask = by_kind["ask"]
    assert ask["to_lane"] == "customer" and [o["recommended"] for o in ask["items"]] == [True, False]
    assert [o["kind"] for o in f["open_items"]] == ["decision"]
    assert {x["lane"] for x in f["actors"]} == {"team", "checks", "customer"}
    assert next(x for x in f["actors"] if x["name"] == "Pat")["received"] == 1  # addressed, never acted
    assert caseflow.build(999) is None


async def test_per_agent_step_limit(clean_db, monkeypatch):
    a = hire(tier="junior")
    registry.update_agent(a.id, {"max_steps": 3}, by="ceo", reason="testing a smaller step budget for this agent")
    assert registry.get_agent(a.id).max_steps == 3
    steps = [{"tools": [{"id": f"t{i}", "name": "list_colleagues", "input": {}}]} for i in range(3)]
    call, seen = scripted(steps + [{"text": "closing"}])
    monkeypatch.setattr(llm, "call", call)
    res = await agent_loop.run_turn(a.id, "wake")
    assert res.status == "max_steps" and len(seen) == 4
