"""Human in the loop (D-054): mail that passed every check waits for a person by its intent's policy; the person's
edit is what goes out and becomes a label and a rule; decisions wait in the case panel; stuck cases ask for a line.
Fake mail provider; the one model call (the lesson) is faked."""
import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.db import session
from app.core.models import Approval, now
from app.core.tools import ToolError
from app.evals.models import GoldItem
from app.mail import service
from app.mail.config import cfg
from app.mail.models import MailDraft
from app.runtime import autonomy, cases, decisions, feedback, inbox, messaging
from tests.mail.test_mail import SUPPLIER, call, ctx, world  # noqa: F401  (fixture)
from tests.runtime.test_operating_model import DECISION, case, in_hours, open_case


@pytest.fixture
def hitl(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(cfg, "hold_by_policy", True)
    monkeypatch.setenv("DECISION_CHANNEL", "app")
    return world


async def ask_supplier(agent, cid, intent="info_request", body="Please send a corrected confirmation at 4.20 EUR."):
    return await call("send_email", ctx(agent), to=SUPPLIER, subject="Order 7 price", body=body, to_name="Sam Supplier",
                      party_kind="supplier", party_key="S-1", intent=intent, case_id=cid)


# ---------- the policy: what waits ----------

async def test_checked_mail_waits_by_intent_and_a_person_can_let_it_go(hitl):
    agent, fake = hitl
    cid = await open_case(agent)
    out = await ask_supplier(agent, cid)
    assert "NOT sent" in out and fake.sent == []
    d = service.get_draft(1)
    assert d.check_id is not None and d.case_id == cid  # it passed the checks before it was held
    items = inbox.needs_you(case_id=cid)
    assert [i["kind"] for i in items] == ["draft"] and items[0]["checks"][0]["name"] == "hard rules"

    autonomy.set_hold("status_request", None, False)
    await service.decide_draft(1, approve=False, note="not yet")
    await ask_supplier(agent, cid, intent="status_request", body="When will order 7 ship?")
    assert len(fake.sent) == 1  # status requests go after the checks

    autonomy.set_hold("info_request", None, False)
    assert autonomy.policy_for("info_request", None).set_by == "human"
    cases.seed_policies()  # a restart keeps the person's setting
    assert autonomy.policy_for("info_request", None).hold is False


def test_offers_always_wait_and_replies_inherit_their_thread():
    assert autonomy.hold_for("status_request", None, offer=True)
    assert autonomy.hold_for("reply", None, thread_intent="commitment")
    assert autonomy.hold_for("made_up", None)  # no policy: it waits


# ---------- the person's edit ----------

async def test_an_edit_goes_out_and_teaches(hitl, monkeypatch):
    agent, fake = hitl
    cid = await open_case(agent)
    await ask_supplier(agent, cid, body="We will deduct the difference from your next invoice unless you correct it.")
    edited = "Please send a corrected order confirmation at the contract price of 4.20 EUR."
    d = await service.decide_draft(1, approve=True, by="human", body=edited, reason="commits_too_much",
                                   note="never threaten deductions in a first request")
    assert fake.sent[0]["text"].startswith(edited)
    assert d.edited and "deduct" in d.original_body and d.body == edited
    wake = [m.body for m in messaging.unread(agent.id) if "EDITED" in m.body]
    assert wake and edited in wake[0]
    with session() as s:
        g = s.scalars(select(GoldItem).where(GoldItem.judge == "mail_check")).one()
    assert (g.label, g.labeler) == ("fail", "human") and "deduct" in g.input  # the checker's view of the original

    class R:
        text = json.dumps({"rule": "In first requests to a supplier, ask for the correction without threatening "
                                   "deductions.", "why": "the person removed a deduction threat"})
        trace_id = None
        cost_usd = 0.0
    seen = {}

    async def fake_call(**kw):
        seen.update(kw)
        return R()
    from app.runtime import llm
    monkeypatch.setattr(llm, "call", fake_call)
    got = await feedback.learn_from_draft(d.id)
    assert got and got["rule"].startswith("In first requests")
    assert "deduct" in seen["messages"][0]["content"] and edited in seen["messages"][0]["content"]
    assert autonomy.buyer_rules("testco") == [f"[a reviewer's correction of our mail] {got['rule']}"]
    view = autonomy.checker_input(intent="info_request", party_kind="supplier", to_name="Sam", to_address=SUPPLIER,
                                  subject="s", body="b", case_id=cid, thread_text="", decision=None)
    assert got["rule"] in view  # the checker checks mail against it
    from app.knowledge import briefing
    assert got["rule"] in briefing.customer_card("testco")[0]  # every agent sees it
    assert feedback.lessons("testco")[0]["rule"] == got["rule"]
    assert feedback.drop_lesson(got["claim_id"]) and autonomy.buyer_rules("testco") == []


async def test_polish_counts_as_approved_and_teaches_nothing(hitl):
    agent, fake = hitl
    cid = await open_case(agent)
    await ask_supplier(agent, cid)
    d = await service.decide_draft(1, approve=True, by="human", body="Please send a corrected confirmation at 4.20 EUR, "
                                   "thank you.", reason="polish")
    assert feedback.outcome_of(d) == "approved" and feedback.human_label(d) == "pass"
    assert not feedback.wants_lesson(d)
    stats = feedback.review_stats("testco")["info_request"]
    assert stats["approved"] == 1 and stats["reviewed"] == 1 and stats["unchanged_rate"] == 1.0
    with session() as s:
        s.add(MailDraft(op="send", agent_id=agent.id, customer_id="testco", to_address=SUPPLIER, body="b", text="b"))
    with pytest.raises(service.MailRefused, match="reason must be"):
        await service.decide_draft(2, approve=False, reason="because")


# ---------- decisions in the case panel ----------

async def test_a_decision_waits_in_the_panel_and_the_person_decides(hitl):
    agent, fake = hitl
    cid = await open_case(agent)
    out = await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(2), **DECISION)
    assert "case panel" in out and fake.sent == []
    with session() as s:
        a = s.scalars(select(Approval)).one()
    assert a.channel == "app" and a.mail_thread_id is None
    assert case(cid).status == "waiting_approval"
    assert "waits for the customer's people in the case panel" in cases.case_card(cid)
    with session() as s:  # past due: still not chased, the person's answer wakes the owner
        s.get(Approval, a.id).due_at = now() - timedelta(hours=1)
        s.get(type(case(cid)), cid).next_action_at = now() - timedelta(minutes=1)
    assert cases.due_cases(agent.id) == []
    item = inbox.needs_you(case_id=cid)[0]
    assert item["kind"] == "decision" and item["recommended"] == "A" and len(item["options"]) == 3
    with pytest.raises(ToolError, match="already has a pending"):
        await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(2), **DECISION)

    got = decisions.decide_by_human(a.id, "A", "go ahead")
    assert "contract_price_enforced" in got["instruction"] and got["owner"] == agent.id
    c = case(cid)
    assert c.stage == "decided" and "close the case as contract_price_enforced" in c.next_action
    with session() as s:
        assert s.get(Approval, a.id).decided_by == "human"
    assert inbox.needs_you(case_id=cid) == []


async def test_the_person_can_send_it_to_the_decider_by_mail(hitl):
    agent, fake = hitl
    cid = await open_case(agent)
    await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(2), **DECISION)
    got = await decisions.forward_by_mail(1)
    assert len(fake.sent) == 1 and "Order 7 price" in fake.sent[0]["subject"] + fake.sent[0]["text"]
    with session() as s:
        a = s.get(Approval, 1)
    assert (a.channel, a.mail_thread_id) == ("mail", got["thread_id"])
    with pytest.raises(ToolError, match="only a pending request in the panel"):
        await decisions.forward_by_mail(1)


# ---------- stuck cases ----------

async def test_a_stuck_case_asks_for_a_line(hitl):
    agent, _ = hitl
    cid = await open_case(agent)
    with session() as s:
        s.get(type(case(cid)), cid).idle_wakes = cases.STALL_AFTER
    assert [i["kind"] for i in inbox.needs_you(case_id=cid)] == ["stuck"]
    inbox.hint(cid, "The buyer agreed 4.20 on the phone; close it on that.")
    assert case(cid).idle_wakes == 0
    assert any("agreed 4.20" in m.body for m in messaging.unread(agent.id))
    s = inbox.summary()
    assert s["total"] == 0


# ---------- standing grants (D-055) ----------

@pytest.mark.parametrize("scope,key", [("case", None), ("supplier", "s-1"), ("person", SUPPLIER), ("agent", None),
                                       ("customer", "testco")])
async def test_a_grant_lets_mail_in_its_scope_go(hitl, scope, key):
    agent, fake = hitl
    cid = await open_case(agent)
    key = key or (str(cid) if scope == "case" else agent.id)
    g = autonomy.grant(scope, key, customer_id="testco", label="x")
    await ask_supplier(agent, cid)
    assert len(fake.sent) == 1  # sent after the checks, no draft
    assert autonomy.revoke(g.id) and not autonomy.revoke(g.id)
    assert autonomy.hold_for("info_request", "testco", case_id=cid, party_kind="supplier", party_key="s-1",
                             to_address=SUPPLIER, agent_id=agent.id)


async def test_offers_still_wait_under_a_grant_and_drafts_offer_the_scopes(hitl):
    agent, fake = hitl
    cid = await open_case(agent)
    autonomy.grant("case", str(cid), customer_id="testco")
    assert autonomy.hold_for("info_request", "testco", offer=True, case_id=cid)
    autonomy.revoke(1)
    await ask_supplier(agent, cid)
    item = inbox.needs_you(case_id=cid)[0]
    assert [o["scope"] for o in item["trust"]] == ["case", "supplier", "person", "agent", "customer"]
    assert item["trust"][3]["record"]["reviewed"] == 0


# ---------- a grant lets held mail go now, and lets the agent decide (D-057) ----------

async def test_a_grant_releases_held_mail_after_checking_it_again(hitl, monkeypatch):
    agent, fake = hitl
    cid = await open_case(agent)
    await ask_supplier(agent, cid)
    assert fake.sent == []
    with session() as s:
        did = s.scalars(select(MailDraft.id).where(MailDraft.case_id == cid)).one()
        s.add(MailDraft(op="send", intent="commitment", agent_id=agent.id, customer_id="testco", to_address=SUPPLIER,
                        party_kind="supplier", party_key="s-1", case_id=cid, subject="offer", body="b", text="b",
                        offer=True))
    gates = []
    real = autonomy.gate

    async def counted(**kw):
        gates.append(kw["intent"])
        return await real(**kw)
    monkeypatch.setattr(autonomy, "gate", counted)
    g = autonomy.grant("case", str(cid), customer_id="testco")
    assert autonomy.drafts_covered(g.id) == [did]  # the offer is not covered
    out = await autonomy.release(g.id)
    assert out == {did: "sent"} and len(fake.sent) == 1 and gates == ["info_request"]
    with session() as s:
        d = s.get(MailDraft, did)
        assert d.status == "approved" and d.decided_by == f"grant:{g.id}"


async def test_under_a_grant_the_agent_decides_itself(hitl):
    agent, fake = hitl
    cid = await open_case(agent)
    autonomy.grant("agent", agent.id, customer_id="testco")
    out = await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(2), **DECISION)
    assert "needs nobody" in out and "option A" in out and "contract_price_enforced" in out
    with session() as s:
        a = s.scalars(select(Approval).where(Approval.case_id == cid)).one()
        assert (a.status, a.channel, a.chosen) == ("decided", "auto", "A")
    assert case(cid).stage == "decided" and fake.sent == []
    assert inbox.needs_you(case_id=cid) == []


async def test_a_decided_request_withdraws_held_mail_that_still_asks_about_it(hitl):
    agent, fake = hitl
    cid = await open_case(agent)
    await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(2), **DECISION)
    with session() as s:
        a = s.scalars(select(Approval)).one()
        s.add(MailDraft(op="send", intent="question", agent_id=agent.id, customer_id="testco",
                        to_address=a.decider_address, party_kind="customer", party_key="testco", case_id=cid,
                        subject="A or B?", body="please confirm", text="please confirm"))
    decisions.decide_by_human(a.id, "A", "")
    with session() as s:
        assert [d.status for d in s.scalars(select(MailDraft).where(MailDraft.case_id == cid))] == ["withdrawn"]
    assert inbox.needs_you(case_id=cid) == []


def test_rules_name_who_set_them(hitl):
    from app.knowledge import store
    store.add_claim("testco", "person", "raj@example.test", "guidance", "Raj approves transport bookings.",
                    source="email:1", trust="customer_staff", source_kind="human")
    store.add_claim("testco", "customer", "testco", "guidance", "Name the policy clause.", source="mail_draft:1",
                    trust="customer_staff", source_kind="human")
    rules = autonomy.buyer_rules("testco")
    assert "[Raj, in their own words] Raj approves transport bookings." in rules
    assert "[a reviewer's correction of our mail] Name the policy clause." in rules


@pytest.mark.real_checker
async def test_the_checker_asks_again_once_on_broken_json(monkeypatch):
    from types import SimpleNamespace

    from app.runtime import llm
    answers = iter(["{not json", json.dumps({"verdict": "pass", "checks": {"a": True}, "reasons": ""})])

    async def fake(**kw):
        return SimpleNamespace(text=next(answers), cost_usd=0.01, trace_id="t")
    monkeypatch.setattr(llm, "call", fake)
    out = await autonomy.judge_mail("x")
    assert out["verdict"] == "pass" and abs(out["cost_usd"] - 0.02) < 1e-9
