"""Langfuse access layer and performance reports, with a fake Langfuse and with none."""
from datetime import UTC, datetime, timedelta

from app.core.db import session
from app.core.models import Case
from app.management import langfuse_client as lf
from app.management import performance
from app.runtime import registry
from tests.management.fakes import FakeLangfuse, add_turn, hire, obs, score, turn_trace


def test_everything_is_empty_without_keys():
    assert lf.enabled() is False
    assert lf.window("a1")["turns"] == [] and lf.scores() == [] and lf.metrics({}) == []
    assert lf.create_score("t", "x", 1.0) is False and lf.add_dataset_item("d", input={}) is False
    assert lf.dataset_items("d") == [] and lf.trace_detail("t") is None and lf.cost_by_model(datetime.now(UTC)) == {}


def test_observations_become_turns(use_langfuse):
    rows = (turn_trace("t1", "a1", version=2, tier="junior", cost=0.2, tool_errors=1)
            + turn_trace("t2", "a1", trigger="experiment")
            + turn_trace("t3", "synthetic-x", extra_tags=["synthetic"])
            + [obs("j1", "GENERATION", "judge-x", user_id=None, cost=0.03, trace_name="judge-x")])
    fake = use_langfuse(FakeLangfuse(rows, page_size=4))  # forces cursor pagination
    data = lf.window(None, datetime.now(UTC) - timedelta(hours=1))
    turns = {t["trace_id"]: t for t in data["turns"]}
    t1 = turns["t1"]
    assert (t1["agent_id"], t1["version"], t1["tier"], t1["role"]) == ("a1", 2, "junior", "analyst")
    assert abs(t1["cost_usd"] - 0.2) < 1e-9 and t1["llm_calls"] == 2
    assert (t1["input_tokens"], t1["output_tokens"]) == (3000, 200)  # cached input counts as input
    assert (t1["tool_calls"], t1["tool_errors"], t1["latency_s"]) == (2, 1, 12.0)
    assert turns["t2"]["experiment"] is True and turns["t3"]["synthetic"] is True
    assert data["other_cost"] == {"judge-x": 0.03}
    assert len([c for c in fake.calls if c[0] == "observations"]) > 1

    detail = lf.trace_detail("t1")
    assert [c["ok"] for c in detail["tool_calls"]] == [False, True]
    assert detail["tool_calls"][0]["input"] == {"query": "select 1"}


def test_langfuse_failure_degrades_and_is_reported(use_langfuse):
    fake = FakeLangfuse()
    fake.api.observations.get_many = lambda **_: (_ for _ in ()).throw(RuntimeError("503"))
    use_langfuse(fake)
    assert lf.window("a1")["turns"] == []
    assert "503" in lf.status()["last_error"]


def test_agent_report_from_local_turns_and_cases(clean_db):
    a = hire()
    add_turn(a.id, cost=0.30, tool_calls=4, tool_errors=1)
    add_turn(a.id, cost=0.10, status="error")
    add_turn(a.id, cost=9.0, dry_run=True)  # experiments never count
    with session() as s:
        s.add(Case(customer_id="testco", type="x", title="t", created_by=a.id, owner_agent_id=a.id, value_amount=1200.0,
                   value_currency="EUR"))
        s.add(Case(customer_id="testco", type="x", title="t2", created_by=a.id, owner_agent_id=a.id, status="resolved",
                   value_amount=300.0, value_currency="EUR"))
    r = performance.agent_report(a.id)
    assert r["turns"] == 2 and r["cost_usd"] == 0.4 and r["cost_per_turn_usd"] == 0.2
    assert r["statuses"] == {"ok": 1, "error": 1} and r["tool_error_rate"] == 0.125
    assert r["sources"] == {"local": 2} and r["langfuse"]["enabled"] is False
    assert r["cases"]["opened"] == 2 and r["cases"]["resolved"] == 1 and r["cases"]["open_now"] == 1
    assert r["cases"]["value_opened"] == {"EUR": 1500.0} and r["cases"]["value_open_now"] == {"EUR": 1200.0}


def test_langfuse_numbers_win_and_scores_join(clean_db, use_langfuse):
    a = hire()
    add_turn(a.id, cost=0.01, trace_id="t1")  # the local log undercounts; Langfuse knows better
    add_turn(a.id, cost=0.05)  # untraced turn is kept
    rows = turn_trace("t1", a.id, cost=0.2) + turn_trace("t9", a.id, cost=0.4) + turn_trace("tx", a.id, trigger="experiment", cost=5)
    use_langfuse(FakeLangfuse(rows, scores=[score("t1", "evidence_cited", 1.0), score("t9", "evidence_cited", 0.0),
                                            score("other", "evidence_cited", 0.0)]))
    r = performance.agent_report(a.id)
    assert r["turns"] == 3 and abs(r["cost_usd"] - 0.65) < 1e-9
    assert r["sources"] == {"both": 1, "local": 1, "langfuse": 1}
    assert r["scores"] == {"evidence_cited": {"mean": 0.5, "n": 2}}


def test_compare_versions_is_honest_about_sample_size(clean_db):
    a = hire()
    for _ in range(6):
        add_turn(a.id, version=1, cost=0.30, minutes_ago=0)
    registry.update_agent(a.id, {"tier": "junior"}, by="ceo", reason="cheaper")
    add_turn(a.id, version=2, cost=0.06, tier="junior", minutes_ago=-1)
    add_turn(a.id, version=2, cost=0.06, tier="junior", minutes_ago=-1)
    c = performance.compare_versions(a.id, 1, 2)
    assert c["changed"] == {"tier": ["mid", "junior"]} and c["reason_for_v2"] == "cheaper"
    assert c["v1"]["turns"] == 6 and c["v2"]["turns"] == 2
    assert c["delta"]["cost_per_turn_ratio"] == 0.2
    assert any("v2 has only 2 turns" in x for x in c["caveats"]) and not any(x.startswith("v1 has only") for x in c["caveats"])


def test_team_report_sorted_by_cost(clean_db):
    cheap, dear = hire(), hire(role="chaser", name="Cy")
    add_turn(cheap.id, cost=0.05)
    add_turn(dear.id, cost=0.50)
    r = performance.team_report()
    assert [x["agent_id"] for x in r["agents"]] == [dear.id, cheap.id]
    assert r["total"]["turns"] == 2 and r["total"]["cost_usd"] == 0.55


def test_budget_per_provider(clean_db, use_langfuse, monkeypatch):
    monkeypatch.setenv("BUDGET_ANTHROPIC_USD", "10")
    a = hire()
    add_turn(a.id, cost=1.0)  # model "p:m" -> provider "p" in the turn log
    fake = use_langfuse(FakeLangfuse())
    fake.metric_rows = [{"providedModelName": "claude-haiku-5-5", "sum_totalCost": 7.0},
                        {"providedModelName": "mystery", "sum_totalCost": 0.5}]
    b = performance.budget()
    anth = b["providers"]["anthropic"]
    assert anth["limit_usd"] == 10 and anth["spent_usd"] == 7.0 and anth["remaining_usd"] == 3.0 and anth["warning"] is True
    assert b["providers"]["openai"]["warning"] is False and b["providers"]["unknown"]["spent_usd"] == 0.5
    assert b["providers"]["p"]["spent_turn_log_usd"] == 1.0
    q = next(c[1] for c in fake.calls if c[0] == "metrics")
    assert q["view"] == "observations" and q["dimensions"] == [{"field": "providedModelName"}]


def test_turn_that_started_before_the_window_is_still_a_turn(use_langfuse):
    rows = [r for r in turn_trace("t1", "a1", version=4, cost=0.2) if r.name != "agent-turn"]  # root row outside the window
    use_langfuse(FakeLangfuse(rows))
    data = lf.window("a1", datetime.now(UTC) - timedelta(hours=1))
    (turn,) = data["turns"]
    assert (turn["agent_id"], turn["version"], turn["latency_s"]) == ("a1", 4, None) and abs(turn["cost_usd"] - 0.2) < 1e-9
    assert data["other_cost"] == {}


def test_traces_of_agents_from_elsewhere_are_not_ours(clean_db, use_langfuse):
    """A test run or a benchmark copy writing to the same Langfuse project must not show up as our turns."""
    a = hire()
    use_langfuse(FakeLangfuse(turn_trace("t-ours", a.id) + turn_trace("t-foreign", "someone-else")))
    turns, _ = performance.collect_turns(None, datetime.now(UTC) - timedelta(hours=1))
    assert [t.key for t in turns] == ["t-ours"]
