"""CEO tools, guard rails, experiments, the seed and the API."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, AgentVersion, Case, Event
from app.core.tools import ToolContext, ToolError, get_tool
from app.management import evaluators as evals
from app.management import experiments, seed, tools
from app.management.models import ExperimentRecord
from app.runtime import llm, registry
from app.runtime.llm import LLMResult
from app.runtime.models import Turn
from tests.management.fakes import FakeLangfuse, add_turn, hire

EXPECT = "cost per turn down by about half, evidence_cited unchanged"
REASON = "Cost per turn is 0.30 USD with evidence_cited at 1.0 over 12 turns; the work is routine."
PROMPT = ("You are the contract analyst. You own checking orders against framework contracts for your customer, "
          "open a case for every breach with evidence, and hand supplier contact to the relations colleague.")
CEO = ToolContext(agent_id="ceo")


async def use(tool_name, /, ctx=CEO, **args):
    spec = get_tool(tool_name)
    out = await spec.fn(ctx, spec.args_model.model_validate(args))
    try:
        return json.loads(out)
    except ValueError:
        return out


@pytest.fixture(autouse=True)
def _seed_ceo(monkeypatch):
    """D-028: a fresh company has no CEO; these tests are about the CEO (step 5 replaces it with the overseer)."""
    monkeypatch.setenv("SEED_CEO", "1")


@pytest.fixture
def company(clean_db):
    seed.startup_seed()
    return registry.get_agent("ceo")


def test_seed_creates_only_the_ceo(clean_db):
    seed.startup_seed()
    seed.startup_seed()  # idempotent
    agents = registry.list_agents()
    assert [a.id for a in agents] == ["ceo"]
    ceo = agents[0]
    assert ceo.location == "sky" and ceo.role == "ceo" and ceo.manager_id is None
    assert set(ceo.tools) == set(tools.MANAGEMENT_TOOLS) and all(get_tool(t) for t in ceo.tools)
    assert ceo.duties[0]["every_minutes"] > 0 and "Review the company" in ceo.duties[0]["instruction"]
    assert len(evals.list_evaluators()) == 6


async def test_ceo_hires_from_nothing(company):
    with pytest.raises(ToolError, match="cites the evidence"):
        await use("hire_agent", name="Bo", title="Contract Analyst", role="contract_analyst", system_prompt=PROMPT, reason="need one", expected_effect=EXPECT)
    with pytest.raises(ToolError, match="system prompt"):
        await use("hire_agent", name="Bo", title="Contract Analyst", role="contract_analyst", system_prompt="Analyse.", reason=REASON, expected_effect=EXPECT)
    out = await use("hire_agent", name="Bo", title="Contract Analyst", role="contract_analyst", system_prompt=PROMPT,
                    tier="mid", tools=["list_cases", "tool_from_the_future"], scope={"customer": "testco"}, reason=REASON, expected_effect=EXPECT)
    assert "id contract-analyst" in out and "tool_from_the_future" in out
    bo = registry.get_agent("contract-analyst")
    assert bo.manager_id == "ceo" and bo.created_by == "ceo" and bo.version == 1
    team = await use("list_team")
    assert team["headcount"] == 2 and {t["id"] for t in team["team"]} == {"ceo", "contract-analyst"}
    available = {t["name"]: t for t in await use("list_available_tools")}
    assert available["remember"]["everyone_has_it"] and available["hire_agent"]["changes_things"]


async def test_headcount_cap(company, monkeypatch):
    monkeypatch.setenv("MAX_HEADCOUNT", "2")
    hire()
    with pytest.raises(ToolError, match="Headcount cap"):
        await use("hire_agent", name="Bo", title="T", role="r", system_prompt=PROMPT, reason=REASON, expected_effect=EXPECT)


async def test_update_records_numbers_and_respects_cooldown(company, monkeypatch):
    a = hire()
    add_turn(a.id, cost=0.30)
    with pytest.raises(ToolError, match="Wait"):  # just hired: nothing to measure yet
        await use("update_agent", agent_id=a.id, changes={"tier": "junior"}, reason=REASON, expected_effect=EXPECT)
    assert "version 2" in await use("update_agent", agent_id=a.id, changes={"status": "paused"}, reason=REASON, expected_effect=EXPECT)  # always allowed
    monkeypatch.setenv("AGENT_CHANGE_COOLDOWN_MINUTES", "0")
    out = await use("update_agent", agent_id=a.id, changes={"tier": "junior"}, reason=REASON, expected_effect=EXPECT)
    assert "version 3" in out and f"compare_versions({a.id}, 2, 3)" in out
    with session() as s:
        v3 = s.scalars(select(AgentVersion).where(AgentVersion.agent_id == a.id, AgentVersion.version == 3)).one()
        updated = s.scalars(select(Event).where(Event.type == "agent.updated").order_by(Event.id.desc())).first()
    assert v3.changed_by == "ceo" and REASON in v3.reason and "measured at decision" in v3.reason and "$0.3/turn" in v3.reason
    assert updated.payload["changes"] == {"tier": ["mid", "junior"]}
    with pytest.raises(ToolError, match="cannot change"):
        await use("update_agent", agent_id=a.id, changes={"location": "sky"}, reason=REASON, expected_effect=EXPECT)
    assert "Nothing changed" in await use("update_agent", agent_id=a.id, changes={"tier": "junior"}, reason=REASON, expected_effect=EXPECT)


async def test_nobody_promotes_themselves(company, monkeypatch):
    monkeypatch.setenv("AGENT_CHANGE_COOLDOWN_MINUTES", "0")
    registry.update_agent("ceo", {"tier": "mid"}, by="system", reason="test")
    with pytest.raises(ToolError, match="raise your own tier"):
        await use("update_agent", agent_id="ceo", changes={"tier": "senior"}, reason=REASON, expected_effect=EXPECT)
    with pytest.raises(ToolError, match="own model"):
        await use("update_agent", agent_id="ceo", changes={"model": "anthropic:claude-opus-5-5"}, reason=REASON, expected_effect=EXPECT)
    assert "version" in await use("update_agent", agent_id="ceo", changes={"tier": "junior"}, reason=REASON, expected_effect=EXPECT)  # down is fine
    with pytest.raises(ToolError, match="fire yourself"):
        await use("fire_agent", agent_id="ceo", reason=REASON)


async def test_fire_guards(company):
    a = hire(manager_id="ceo")
    with session() as s:
        s.add(Case(customer_id="testco", type="x", title="open one", owner_agent_id=a.id, created_by=a.id))
    with pytest.raises(ToolError, match="last analyst"):
        await use("fire_agent", agent_id=a.id, reason=REASON)
    b = hire(name="Second", manager_id="ceo")  # another analyst exists now
    assert "has been fired" in await use("fire_agent", agent_id=a.id, reason=REASON)
    assert registry.get_agent(a.id).status == "fired" and registry.get_agent(b.id).status == "active"
    with pytest.raises(ToolError, match="your own manager"):
        await use("fire_agent", ctx=ToolContext(agent_id=b.id), agent_id="ceo", reason=REASON)
    with pytest.raises(ToolError, match="only one at the top"):
        await use("fire_agent", ctx=ToolContext(agent_id="outsider"), agent_id="ceo", reason=REASON)
    with pytest.raises(ToolError, match="No agent"):
        await use("fire_agent", agent_id="ghost", reason=REASON)


async def test_review_shows_whether_the_last_decision_worked(company, monkeypatch):
    monkeypatch.setenv("AGENT_CHANGE_COOLDOWN_MINUTES", "0")
    a = hire()
    add_turn(a.id, cost=0.30, minutes_ago=0)
    first = await use("record_review", subject_agent=a.id, rating="mixed", verdict="Good work but expensive for routine checks.",
                      metrics={"cost_per_turn_usd": 0.30}, decision="Demote to junior and re-check.")
    assert first["recorded_for"] == f"{a.id} v1" and "since_previous_review" not in first
    await use("update_agent", agent_id=a.id, changes={"tier": "junior"}, reason=REASON, expected_effect=EXPECT)
    add_turn(a.id, version=2, tier="junior", cost=0.05, minutes_ago=0)
    add_turn(a.id, version=2, tier="junior", cost=0.05, minutes_ago=0)
    perf = await use("agent_performance", agent_id=a.id)
    since = perf["since_last_review"]
    assert since["decision"].startswith("Demote") and (since["version_then"], since["version_now"]) == (1, 2)
    assert since["cost_per_turn_usd"]["then"] == 0.3 and since["cost_per_turn_usd"]["delta"] < 0
    assert perf["history"][0]["version"] == 2 and perf["turns_by_version"] == {"1": 1, "2": 2}
    second = await use("record_review", subject_agent=a.id, rating="mixed", verdict="Cheaper, quality not yet measured.",
                       metrics={"cost_per_turn_usd": 0.13}, decision="no change; wait for scores")
    assert second["since_previous_review"]["review_id"] == first["review_id"]
    with session() as s:
        ev = s.scalars(select(Event).where(Event.type == "review.completed").order_by(Event.id)).all()
    assert len(ev) == 2 and ev[0].agent_id == "ceo" and set(ev[0].payload) == {"subject_agent", "verdict", "metrics", "decision"}
    cmp = await use("compare_versions", agent_id=a.id, v1=1, v2=2)
    assert cmp["delta"]["cost_per_turn_ratio"] < 1 and cmp["caveats"]


def scripted_model():
    """A model that opens a case with unsourced evidence on the junior tier and a sourced one otherwise."""
    seen = []

    async def call(**kw):
        seen.append(kw)
        if kw.get("json_schema"):
            return LLMResult(text=json.dumps({"reasoning": "r", "applicable": True, "passed": True}), cost_usd=0.001)
        cheap = kw["model"] == "junior"
        if any(isinstance(m["content"], list) and m["content"][0].get("type") == "tool_result" for m in kw["messages"]):
            return LLMResult(text="Opened a case.", stop_reason="end", cost_usd=0.01 if cheap else 0.10,
                             input_tokens=100, output_tokens=10, raw_assistant_message={"role": "assistant", "content": "Opened a case."})
        tc = [{"id": "c1", "name": "open_case", "input": {
            "type": "x", "title": "Paid above contract", "summary": "s",
            "evidence": [{"source": "" if cheap else "orders row 3", "quote": "4.65"}]}}]
        return LLMResult(text="", tool_calls=tc, stop_reason="tool_use", cost_usd=0.01 if cheap else 0.10, input_tokens=100,
                         output_tokens=10, raw_assistant_message={"role": "assistant", "content": [
                             {"type": "tool_use", **tc[0]}]})

    return call, seen


async def test_experiment_compares_without_touching_the_live_agent(company, monkeypatch):
    a = hire()
    for i in range(3):
        add_turn(a.id, input_text=f"Check order batch {i}.")
    call, seen = scripted_model()
    monkeypatch.setattr(llm, "call", call)
    with pytest.raises(ToolError, match="cannot test"):
        await use("run_experiment", agent_id=a.id, candidate_changes={"name": "x"})
    out = await use("run_experiment", agent_id=a.id, candidate_changes={"tier": "junior"}, limit=3)
    base, cand, cmp = out["baseline"], out["candidate"], out["comparison"]
    assert base["items"] == cand["items"] == 3 and base["ok"] == cand["ok"] == 3
    assert cmp["cost_per_turn_usd"] == {"baseline": 0.2, "candidate": 0.02, "ratio": 0.1}
    assert cmp["scores"]["evidence_cited"]["delta"] == -1.0  # cheaper, and worse: the numbers say so
    assert cmp["scores"]["no_tool_errors"]["delta"] == 0.0
    assert any("fewer than" in c for c in out["caveats"])
    assert {k["model"] for k in seen if not k.get("json_schema")} == {"mid", "junior"}
    assert any("Check order batch 1." in k["messages"][0]["content"] for k in seen if not k.get("json_schema"))
    live = registry.get_agent(a.id)
    assert (live.tier, live.version) == ("mid", 1)
    with session() as s:
        assert s.scalars(select(Case)).all() == []  # dry run: no case was really opened
        assert all(t.dry_run for t in s.scalars(select(Turn).where(Turn.trigger == "experiment")))
        assert s.scalars(select(ExperimentRecord)).one().candidate == {"tier": "junior"}
        assert s.scalar(select(Agent.status).where(Agent.id == a.id)) == "active"


async def test_experiment_runs_as_langfuse_experiment_on_the_dataset(company, use_langfuse, monkeypatch):
    a = hire()
    for i in range(2):
        add_turn(a.id, input_text=f"Check order batch {i}.", trace_id=f"t{i}")
    fake = use_langfuse(FakeLangfuse())
    built = await use("build_dataset", agent_id=a.id)
    assert built["added"] == {"hard_case": 0, "sample": 2} and built["stored_in_langfuse"]
    call, _ = scripted_model()
    monkeypatch.setattr(llm, "call", call)
    out = await experiments.run_experiment(a.id, {"tier": "junior"}, limit=5, with_judges=False, by="ceo")
    assert out["dataset"] == f"agent-turns/{a.id}" and out["candidate"]["items"] == 2
    assert out["candidate"]["experiment_url"].startswith("https://langfuse.test/experiments/")
    runs = [c for c in fake.calls if c[0] == "experiment"]
    assert len(runs) == 2 and "baseline v1" in runs[0][1] and "candidate" in runs[1][1]
    assert out["comparison"]["scores"]["evidence_cited"] == {
        "baseline": {"mean": 1.0, "n": 2}, "candidate": {"mean": 0.0, "n": 2}, "delta": -1.0}


async def test_evaluator_tools(company, monkeypatch):
    a = hire()
    add_turn(a.id, status="error")
    made = await use("create_evaluator", name="deadline_stated", description="Emails say by when an answer is needed.",
                     applies_to="email", prompt="Pass only if the email names a date by which an answer is expected.")
    assert "deadline_stated" in made
    with pytest.raises(ToolError, match="rubric"):
        await use("create_evaluator", name="vague", description="d", prompt="be good")
    assert "inactive" in await use("update_evaluator", name="deadline_stated", changes={"active": False})
    listed = await use("list_evaluators")
    assert len(listed["evaluators"]) == 7 and "evidence_cited" in listed["code_checks_available"]

    async def no_judge(**kw):
        return LLMResult(text=json.dumps({"reasoning": "r", "applicable": True, "passed": True}))

    monkeypatch.setattr(llm, "call", no_judge)
    ran = await use("run_evaluators", agent_id=a.id)
    assert ran["scored"]["no_tool_errors"][a.id] == {"mean": 0.0, "n": 1}
    perf = await use("agent_performance", agent_id=a.id)
    assert perf["scores"]["no_tool_errors"] == {"mean": 0.0, "n": 1}
    assert perf["recent_failures"][0]["evaluator"] == "no_tool_errors"
    team = await use("team_performance", window_hours=24)
    assert team["agents"][0]["agent_id"] == a.id and team["agents"][0]["scores"]["no_tool_errors"]["n"] == 1


def test_api(company):
    a = hire()
    add_turn(a.id, cost=0.2)
    from app.main import app

    c = TestClient(app)  # no lifespan: the scheduler and pollers stay off
    perf = c.get("/api/management/performance").json()
    assert [x["agent_id"] for x in perf["agents"]] == [a.id, "ceo"]
    assert c.get(f"/api/management/performance?agent_id={a.id}").json()["cost_usd"] == 0.2
    assert c.get("/api/management/performance?agent_id=ghost").status_code == 404
    assert c.get("/api/management/reviews").json() == []
    assert len(c.get("/api/management/evaluators").json()) == 6
    budget = c.get("/api/management/budget").json()
    assert set(budget["providers"]) >= {"anthropic", "openai"} and budget["total"]["limit_usd"] == 250.0
    assert c.get("/api/management/experiments").json() == []


async def test_prediction_is_required_and_checked_later(company, monkeypatch):
    monkeypatch.setenv("AGENT_CHANGE_COOLDOWN_MINUTES", "0")
    monkeypatch.setenv("MIN_SAMPLE_FOR_COMPARISON", "2")
    a, b = hire(), hire(role="chaser", name="Cy")
    add_turn(a.id, cost=0.30, minutes_ago=0)
    with pytest.raises(ToolError, match="before you do it"):
        await use("update_agent", agent_id=a.id, changes={"tier": "junior"}, reason=REASON, expected_effect="")
    with pytest.raises(ToolError, match="expected_direction"):
        await use("update_agent", agent_id=a.id, changes={"tier": "junior"}, reason=REASON, expected_effect=EXPECT,
                  expected_direction="sideways")
    first = await use("update_agent", agent_id=a.id, changes={"tier": "junior"}, reason=REASON, expected_effect=EXPECT,
                      expected_metric="cost_per_turn_usd", expected_direction="down", problem="Routine work on a costly tier")
    assert "first recorded attempt at problem 'routine_work_on_a_costly_tier'" in first
    add_turn(a.id, version=2, tier="junior", cost=0.40, minutes_ago=0)  # the prediction was wrong: it got dearer
    add_turn(a.id, version=2, tier="junior", cost=0.40, minutes_ago=0)
    perf = await use("agent_performance", agent_id=a.id)
    (attempt,) = perf["past_changes"]
    assert attempt["changes"] == {"tier": ["mid", "junior"]} and attempt["versions"] == [1, 2]
    assert attempt["predicted"] == {"effect": EXPECT, "metric": "cost_per_turn_usd", "direction": "down"}
    seen = attempt["observed"]["predicted_metric"]
    assert (seen["before"], seen["after"], seen["n_after"]) == (0.3, 0.4, 2)
    assert seen["outcome"] == "not as predicted: went up, predicted down"

    # undoing it is another attempt; the failed one stays and is marked as reverted
    await use("update_agent", agent_id=a.id, changes={"tier": "mid"}, reason=REASON,
              expected_effect="cost per turn back to about 0.30 USD", problem="routine_work_on_a_costly_tier")
    # the same problem on another agent: the CEO is shown what happened last time, across agents
    again = await use("update_agent", agent_id=b.id, changes={"tier": "junior"}, reason=REASON, expected_effect=EXPECT,
                      problem="routine_work_on_a_costly_tier")
    assert "Earlier attempts at problem" in again and "went up, predicted down" in again and a.id in again
    hist = await use("change_history", problem="routine work on a costly tier")
    assert hist["problems_seen"] == {"routine_work_on_a_costly_tier": 3}
    assert [(h["agent_id"], h["versions"]) for h in hist["attempts"]] == [(b.id, [1, 2]), (a.id, [2, 3]), (a.id, [1, 2])]
    assert hist["attempts"][2]["reverted_in_version"] == 3 and "reverted_in_version" not in hist["attempts"][1]
    review = await use("record_review", subject_agent=a.id, rating="mixed", verdict="The demotion made it dearer; undone.",
                       metrics={"cost_per_turn_usd": 0.4}, decision="reverted to mid")
    assert len(review["past_changes_predicted_vs_observed"]) == 2
    everything = await use("change_history")
    assert {h["kind"] for h in everything["attempts"]} == {"update"}
    from app.main import app
    assert len(TestClient(app).get(f"/api/management/changes?agent_id={a.id}").json()["attempts"]) == 2


async def test_hire_and_fire_are_remembered(company):
    await use("hire_agent", name="Bo", title="Contract Analyst", role="contract_analyst", system_prompt=PROMPT,
              reason=REASON, expected_effect="first contract cases opened within a day", problem="no_contract_coverage")
    hire(role="contract_analyst", name="Other", manager_id="ceo")
    await use("fire_agent", agent_id="contract-analyst", reason=REASON)
    hist = await use("change_history", agent_id="contract-analyst")
    assert [h["kind"] for h in hist["attempts"]] == ["fire", "hire"]
    assert hist["attempts"][1]["predicted"]["effect"].startswith("first contract cases")


async def test_experiment_says_which_items_it_used(company, monkeypatch):
    a = hire()
    for i in range(8):
        add_turn(a.id, input_text=f"Check order batch {i}.")
    call, _ = scripted_model()
    monkeypatch.setattr(llm, "call", call)
    dev = await use("run_experiment", agent_id=a.id, candidate_changes={"effort": "low"}, split="dev", include_baseline=False)
    hold = await use("run_experiment", agent_id=a.id, candidate_changes={"effort": "low"}, split="holdout", include_baseline=False)
    dev_ids, hold_ids = {i["id"] for i in dev["items_used"]}, {i["id"] for i in hold["items_used"]}
    assert dev_ids and hold_ids and not dev_ids & hold_ids and len(dev_ids | hold_ids) == 8
    assert not any(i["used_in_earlier_experiment"] for i in dev["items_used"] + hold["items_used"])
    assert not any("already replayed" in c for c in hold["caveats"])
    again = await use("run_experiment", agent_id=a.id, candidate_changes={"effort": "low"}, split="dev", include_baseline=False)
    assert all(i["used_in_earlier_experiment"] for i in again["items_used"])
    assert any("already replayed" in c and "holdout" in c for c in again["caveats"])
    with session() as s:
        ev = s.scalars(select(Event).where(Event.type == "experiment.completed").order_by(Event.id)).all()
    assert len(ev) == 3 and ev[0].agent_id == "ceo" and ev[0].payload["subject_agent"] == a.id
    assert ev[0].payload["candidate"] == {"effort": "low"} and "comparison" in ev[0].payload


async def test_mail_autonomy_is_set_from_above_only(company, monkeypatch):
    monkeypatch.setenv("AGENT_CHANGE_COOLDOWN_MINUTES", "0")
    lead = hire(role="lead", name="Lea", manager_id="ceo")
    worker = hire(name="Wim", manager_id=lead.id)
    peer = hire(role="peer", name="Pia", manager_id="ceo")
    trust = {"customer": "testco", "mail_autonomy": "send"}
    with pytest.raises(ToolError, match="your own mail autonomy"):
        await use("update_agent", ctx=ToolContext(agent_id=worker.id), agent_id=worker.id, changes={"scope": trust},
                  reason=REASON, expected_effect=EXPECT)
    with pytest.raises(ToolError, match="above"):
        await use("update_agent", ctx=ToolContext(agent_id=peer.id), agent_id=worker.id, changes={"scope": trust},
                  reason=REASON, expected_effect=EXPECT)
    with pytest.raises(ToolError, match="must be one of"):
        await use("update_agent", agent_id=worker.id, changes={"scope": {"mail_autonomy": "always"}},
                  reason=REASON, expected_effect=EXPECT)
    # the direct manager and anyone above may
    await use("update_agent", ctx=ToolContext(agent_id=lead.id), agent_id=worker.id, changes={"scope": trust},
              reason=REASON, expected_effect=EXPECT, expected_metric="draft_approval_rate", expected_direction="same")
    assert registry.get_agent(worker.id).scope["mail_autonomy"] == "send"
    # dropping the key is a change too: a peer may not do it
    with pytest.raises(ToolError, match="above"):
        await use("update_agent", ctx=ToolContext(agent_id=peer.id), agent_id=worker.id,
                  changes={"scope": {"customer": "testco"}}, reason=REASON, expected_effect=EXPECT)
    await use("update_agent", agent_id=worker.id, changes={"scope": {"customer": "testco", "mail_autonomy": "review"}},
              reason=REASON, expected_effect=EXPECT)
    # other scope edits do not need the chain
    await use("update_agent", ctx=ToolContext(agent_id=worker.id), agent_id=worker.id,
              changes={"scope": {"customer": "other", "mail_autonomy": "review"}}, reason=REASON, expected_effect=EXPECT)
    # at hire: only the new agent's manager or someone above it
    with pytest.raises(ToolError, match="manager"):
        await use("hire_agent", ctx=ToolContext(agent_id=peer.id), name="Ned", title="T", role="r", system_prompt=PROMPT,
                  manager_id=lead.id, scope={"mail_autonomy": "send"}, reason=REASON, expected_effect=EXPECT)
    await use("hire_agent", name="Ned", title="T", role="r", system_prompt=PROMPT, manager_id=lead.id,
              scope={"mail_autonomy": "send"}, reason=REASON, expected_effect=EXPECT)


async def test_performance_shows_mail_autonomy_and_draft_outcomes(company):
    from datetime import UTC, datetime, timedelta

    from app.mail.models import MailDraft

    senior = hire(name="Sen", tier="senior", manager_id="ceo")
    junior = hire(name="Jun", tier="junior", manager_id="ceo")
    blocked = hire(name="Blo", tier="senior", manager_id="ceo", scope={"customer": "testco", "mail_autonomy": "review"})
    t0 = datetime.now(UTC) - timedelta(hours=1)
    with session() as s:
        for status, minutes in (("approved", 10), ("approved", 30), ("rejected", 20), ("pending", None)):
            s.add(MailDraft(op="send", status=status, agent_id=junior.id, to_address="x@example.com", subject="s", body="b",
                            text="b", created_at=t0, decided_by="ceo" if minutes else "",
                            note="Name the order." if status == "rejected" else "",
                            decided_at=t0 + timedelta(minutes=minutes) if minutes else None))
    # D-023: nobody's mail waits for a manager any more; drafts held by the founder's brake are still counted.
    jun = (await use("agent_performance", agent_id=junior.id))["mail"]
    assert jun["autonomy"] == "send" and jun["reviewer"] == "founder (human)"
    author = jun["as_author"]
    assert (author["approved"], author["rejected"], author["pending"], author["approval_rate"]) == (2, 1, 1, 0.667)
    assert author["recent_rejections"][0]["note"] == "Name the order."
    boss = (await use("agent_performance", agent_id="ceo"))["mail"]["as_reviewer"]
    assert (boss["decided"], boss["approved"], boss["rejected"], boss["waiting_on_it_now"]) == (3, 2, 1, 0)  # pending mail waits for the founder now
    assert boss["wait_avg_minutes"] == 20.0 and boss["wait_median_minutes"] == 20.0


async def test_reviews_and_draft_decisions_become_scores_on_the_judged_work(company, use_langfuse):
    from datetime import UTC, datetime, timedelta

    from app.mail.models import MailDraft
    from app.management import judgements
    from tests.management.fakes import FakeLangfuse, add_turn

    fake = use_langfuse(FakeLangfuse([]))
    a = hire(name="Rev", manager_id="ceo")
    add_turn(a.id, trace_id="t-old", minutes_ago=60 * 30)
    add_turn(a.id, trace_id="t-new", minutes_ago=10)
    out = await use("record_review", subject_agent=a.id, rating="good", verdict="Solid evidence, cheap enough.",
                    metrics={"cost_per_turn_usd": 0.1}, decision="no change")
    assert out["shown_on_turns"] == 1
    (sc,) = [c for c in fake.created_scores if c["name"] == "ceo_review"]
    assert (sc["trace_id"], sc["value"]) == ("t-new", 1.0) and "no change" in sc["comment"]
    # a decided draft lands on the trace of the turn that wrote it, once
    written = datetime.now(UTC) - timedelta(minutes=10, seconds=-5)
    with session() as s:
        s.add(MailDraft(op="send", status="rejected", agent_id=a.id, to_address="x@example.com", subject="s", body="b",
                        text="b", created_at=written, decided_by="ceo", note="Wrong person.",
                        decided_at=written + timedelta(minutes=3)))
        s.add(MailDraft(op="send", status="pending", agent_id=a.id, to_address="x@example.com", subject="p", body="b",
                        text="b", created_at=written))
    assert judgements.sweep_drafts() == 1 and judgements.sweep_drafts() == 0
    (dr,) = [c for c in fake.created_scores if c["name"] == "draft_review"]
    assert (dr["trace_id"], dr["value"]) == ("t-new", 0.0) and "Wrong person." in dr["comment"]
    # judgements stay out of the evaluator averages the CEO reads
    fake.scores_rows = []
    perf = await use("agent_performance", agent_id=a.id)
    assert "ceo_review" not in json.dumps(perf.get("scores", {})) and "draft_review" not in json.dumps(perf.get("scores", {}))


async def test_step_budget_is_bounded(company, monkeypatch):
    monkeypatch.setenv("AGENT_CHANGE_COOLDOWN_MINUTES", "0")
    a = hire(name="Ste")
    for bad in (3, 41, "28", 12.5):
        with pytest.raises(ToolError, match="max_steps"):
            await use("update_agent", agent_id=a.id, changes={"max_steps": bad}, reason=REASON, expected_effect=EXPECT)
    out = await use("update_agent", agent_id=a.id, changes={"max_steps": 28}, reason=REASON, expected_effect=EXPECT,
                    expected_metric="finding_supported", expected_direction="same", problem="analyst_coverage")
    assert registry.get_agent(a.id).max_steps == 28 and "version" in json.dumps(out)
