"""D-067: experiments end in a verdict computed in code, mail is rehearsed through the real gate, and a role learns
through a playbook that survives template syncs and holds no case specifics."""
import pytest
from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, Customer
from app.management import experiments, playbooks
from app.management.models import RolePlaybook
from app.runtime import agent as runner
from app.runtime import autonomy, registry
from app.runtime.models import MailCheck
from app.runtime.registry import AgentSpec


def _arm(cost, ok=10, items=10, **scores):
    return {"items": items, "ok": ok, "cost_per_turn_usd": cost,
            "scores": {k: {"mean": v[0], "n": v[1]} for k, v in scores.items()}}


DECIDING = {"mail_gate_pass", "no_tool_errors", "mail_complete"}


def test_cheaper_tier_with_quality_held_is_adopted():
    base = _arm(0.05, mail_gate_pass=(0.8, 8), no_tool_errors=(1.0, 10), wrote_mail=(0.8, 10))
    cand = _arm(0.005, mail_gate_pass=(0.75, 8), no_tool_errors=(1.0, 10), wrote_mail=(0.8, 10))
    v = experiments.verdict(base, cand, {"tier": "junior"}, DECIDING)
    assert v["verdict"] == "adopt" and "mail_gate_pass" in v["covered"]


def test_quality_drop_beyond_noise_is_rejected():
    base = _arm(0.05, mail_gate_pass=(0.9, 10), wrote_mail=(0.9, 10))
    cand = _arm(0.005, mail_gate_pass=(0.3, 10), wrote_mail=(0.9, 10))
    v = experiments.verdict(base, cand, {"tier": "junior"}, DECIDING)
    assert v["verdict"] == "reject" and "mail_gate_pass" in v["reasons"][0]


def test_writing_less_counts_as_worse():
    base = _arm(0.05, mail_gate_pass=(1.0, 9), wrote_mail=(0.9, 10))
    cand = _arm(0.005, mail_gate_pass=(1.0, 5), wrote_mail=(0.3, 10))
    v = experiments.verdict(base, cand, {"tier": "junior"}, DECIDING)
    assert v["verdict"] == "reject" and any("does less" in r for r in v["reasons"])


def test_one_or_two_mails_are_inconclusive_not_a_quiet_no():
    base = _arm(0.05, ok=5, items=5, mail_complete=(1.0, 1), no_tool_errors=(1.0, 5))
    cand = _arm(0.005, ok=5, items=5, mail_complete=(0.0, 1), no_tool_errors=(1.0, 5))
    v = experiments.verdict(base, cand, {"tier": "junior"}, DECIDING)
    assert v["verdict"] == "inconclusive" and "n≥" in v["reasons"][0]


def test_uncalibrated_judge_never_decides():
    base = _arm(0.05, finding_supported=(1.0, 10), mail_gate_pass=(0.8, 10))
    cand = _arm(0.005, finding_supported=(0.0, 10), mail_gate_pass=(0.8, 10))
    v = experiments.verdict(base, cand, {"tier": "junior"}, DECIDING)
    assert v["verdict"] == "adopt" and "finding_supported" not in v["covered"]


def test_a_playbook_needs_a_target_and_a_holdout():
    base = _arm(0.05, mail_gate_pass=(0.5, 10))
    cand = _arm(0.05, mail_gate_pass=(0.95, 10))
    assert experiments.verdict(base, cand, {"playbook": "x"}, DECIDING)["verdict"] == "inconclusive"
    dev = experiments.verdict(base, cand, {"playbook": "x"}, DECIDING, target_metric="mail_gate_pass", split="dev")
    assert dev["verdict"] == "confirm_on_holdout"
    held = experiments.verdict(base, cand, {"playbook": "x"}, DECIDING, target_metric="mail_gate_pass",
                               split="holdout")
    assert held["verdict"] == "adopt"


def test_gate_scores_read_the_rehearsed_mail():
    out = {"tool_calls": [
        {"name": "send_email", "ok": True, "result": "(rehearsal) the mail to X passed every check"},
        {"name": "reply_email", "ok": False, "result": "The mail checker stopped this mail; asks twice"},
        {"name": "sql", "ok": True, "result": "rows"}]}
    scores = {e.name: e.value for e in experiments.gate_scores(out)}
    assert scores == {"wrote_mail": 1.0, "mail_gate_pass": 0.5}
    assert {e.name: e.value for e in experiments.gate_scores({"tool_calls": []})} == {"wrote_mail": 0.0}


async def test_rehearsed_gate_records_nothing_in_production(clean_db):
    tok = autonomy.REHEARSAL.set([])
    try:
        with pytest.raises(autonomy.Refused):
            await autonomy.gate(agent_id="a", customer_id="t", case_id=None, thread_id=None, intent="nonsense",
                                party_kind="supplier", to_address="x@y.example", to_name="X", subject="s", body="b")
        outcomes = autonomy.REHEARSAL.get()
    finally:
        autonomy.REHEARSAL.reset(tok)
    assert outcomes and outcomes[0]["verdict"] == "fail" and outcomes[0]["stage"] == "hard"
    with session() as s:
        assert s.scalars(select(MailCheck)).all() == []


def _people(clean):
    with session() as s:
        s.add(Customer(id="t", name="Testwerk GmbH", workspace_path="/nowhere"))


def test_playbook_refuses_case_specifics(clean_db):
    _people(clean_db)
    registry.hire_agent(AgentSpec(name="Nora", title="Lead", role="account_lead", system_prompt="x" * 100,
                                  scope={"customer": "t"}), by="system")
    good = ("- When a supplier names a date for its own check, ask for the outcome on that date, not before.\n"
            "- Ask one thing per mail; a second request goes in its own mail.")
    assert playbooks.problems(good) == []
    for bad, why in [("- Chase case #12 daily until it closes, it matters a lot.", "case"),
                     ("- Write to buyer@testwerk.example first when the price is above the contract.", "email"),
                     ("- Claim EUR 14,280 back from the supplier on the next mail you write.", "amount"),
                     ("- Always copy Nora on mail to the supplier when a claim goes out.", "names"),
                     ("- Testwerk wants every claim in one mail; never split a claim over mails.", "names")]:
        assert playbooks.problems(bad), why


def test_adopted_playbook_reaches_every_agent_of_the_role_and_survives_a_resync(clean_db):
    _people(clean_db)
    a = registry.hire_agent(AgentSpec(name="Ilka", title="Owner", role="case_owner", system_prompt="Template " * 20,
                                      scope={"customer": "t"}), by="system")
    text = "- Ask one thing per mail; a second request goes in its own mail, so the reply can close one question."
    row = playbooks.adopt("case_owner", text, by="overseer", reason="mail gate refusals for stacked asks",
                          experiment_id=None)
    assert row.version == 1 and registry.get_agent(a.id).version == 2
    cfg = runner._config(registry.get_agent(a.id), None)
    assert "playbook v1" in runner._playbook_section(cfg) and text in runner._playbook_section(cfg)
    registry.update_agent(a.id, {"system_prompt": "Template v2 " * 20}, by="system", reason="role template sync")
    cfg = runner._config(registry.get_agent(a.id), None)
    assert text in runner._playbook_section(cfg)  # the sync replaced the prompt, not what the role learned
    cand = runner._config(registry.get_agent(a.id), {"playbook": "- something else entirely, as a candidate rule."})
    assert "candidate" in runner._playbook_section(cand) and text not in runner._playbook_section(cand)
    with pytest.raises(ValueError, match="cannot be adopted"):
        playbooks.adopt("case_owner", "- Ilka writes every mail on case #4.", by="overseer", reason="r",
                        experiment_id=None)
    with session() as s:
        assert s.scalars(select(RolePlaybook)).one().version == 1
        assert s.scalar(select(Agent.version).where(Agent.id == a.id)) == 3


async def test_experiment_on_open_cases_rehearses_mail_and_sends_nothing(clean_db, monkeypatch):
    import json as _json

    from app.core.models import Case
    from app.mail.models import MailMessage, MailThread
    from app.runtime import llm
    from app.runtime.llm import LLMResult

    _people(clean_db)
    a = registry.hire_agent(AgentSpec(name="Ilka", title="Owner", role="case_owner", system_prompt="Own cases. " * 10,
                                      tools=["reply_email", "get_case"], scope={"customer": "t"}), by="system")
    with session() as s:
        cases = [Case(customer_id="t", type="short_receipt", title=f"c{i}", owner_agent_id=a.id) for i in range(6)]
        s.add_all(cases)
        s.flush()
        for c in cases:
            t = MailThread(customer_id="t", counterpart_address=f"s{c.id}@sup.example", kind="supplier",
                           party_key="sup-a", case_id=c.id, owner_agent_id=a.id, subject="Short delivery")
            s.add(t)
            s.flush()
            s.add(MailMessage(thread_id=t.id, direction="in", from_address=t.counterpart_address,
                              to_address="us@x.example", subject="Short delivery", text="We shipped 90 of 100."))
    with session() as s:
        by_case = {t.case_id: t.id for t in s.scalars(select(MailThread))}

    async def call(**kw):
        if kw.get("json_schema"):
            return LLMResult(text=_json.dumps({"reasoning": "r", "applicable": True, "passed": True}), cost_usd=0.001)
        cheap = kw["model"] == "junior"
        if any(isinstance(m["content"], list) and m["content"][0].get("type") == "tool_result" for m in kw["messages"]):
            return LLMResult(text="Asked for the rest.", stop_reason="end", cost_usd=0.002 if cheap else 0.02,
                             raw_assistant_message={"role": "assistant", "content": "Asked for the rest."})
        case = int(kw["messages"][0]["content"].split("next step on case #")[1].split("\n")[0])
        tc = [{"id": "c1", "name": "reply_email", "input": {
            "thread_id": by_case[case], "intent": "info_request",
            "body": "Thank you. When will the remaining 10 pieces ship, and with which delivery note?"}}]
        return LLMResult(text="", tool_calls=tc, stop_reason="tool_use", cost_usd=0.002 if cheap else 0.02,
                         raw_assistant_message={"role": "assistant", "content": [{"type": "tool_use", **tc[0]}]})

    monkeypatch.setattr(llm, "call", call)
    out = await experiments.run_experiment(a.id, {"tier": "junior"}, limit=6, with_judges=False, by="overseer")
    assert out["source"] == "open_cases" and out["candidate"]["items"] == 6
    assert out["candidate"]["scores"]["mail_gate_pass"] == {"mean": 1.0, "n": 6}
    assert out["candidate"]["mails_drafted"] == 6 and out["baseline"]["mails_drafted"] == 6
    assert out["verdict"]["verdict"] == "adopt", out["verdict"]
    with session() as s:
        assert s.scalars(select(MailMessage).where(MailMessage.direction == "out")).all() == []
        assert s.scalars(select(MailCheck)).all() == []
    assert registry.get_agent(a.id).tier == "mid"
