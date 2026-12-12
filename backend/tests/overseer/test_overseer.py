"""Step 5 (D-037): load, case owners per supplier, the clock, and what the overseer may not do."""
import pytest
from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, Case, Customer, Message, now
from app.core.tools import ToolError
from app.mail.models import MailThread
from app.management import guardrails
from app.runtime import messaging
from app.overseer import clock, staffing
from app.runtime import roles


def _company(n_a=3, n_b=1):
    with session() as s:
        s.add(Customer(id="t", name="Testwerk", workspace_path="/nowhere"))
    lead = roles.ensure_account_lead("t")
    with session() as s:
        for i in range(n_a):
            s.add(Case(customer_id="t", type="short_receipt", title=f"a{i}", owner_agent_id=lead,
                       subject={"supplier": "SUP-A"}, next_action_at=now(), value_amount=10.0, value_currency="EUR"))
        for i in range(n_b):
            s.add(Case(customer_id="t", type="short_receipt", title=f"b{i}", owner_agent_id=lead,
                       subject={"supplier_ids": ["SUP-B"]}))
        s.flush()
        first_a = s.scalars(select(Case).where(Case.title == "a0")).one().id
        s.add(MailThread(customer_id="t", counterpart_address="x@a.example", kind="supplier", party_key="sup-a",
                         case_id=first_a, owner_agent_id=lead))
        s.add(MailThread(customer_id="t", counterpart_address="y@b.example", kind="supplier", party_key="sup-b",
                         owner_agent_id=lead))
    return lead


def test_supplier_of_reads_every_spelling():
    c = Case(subject={"supplier_id": "SUP-9"})
    assert staffing.supplier_of(c) == "sup-9"
    assert staffing.supplier_of(Case(subject={"supplier_ids": ["X", "Y"]})) is None
    t = MailThread(kind="supplier", party_key="sup-7")
    assert staffing.supplier_of(Case(subject={}), [t]) == "sup-7"


def test_load_flags_an_overloaded_owner(clean_db, monkeypatch):
    lead = _company()
    monkeypatch.setenv("OVERSEER_MAX_OPEN", "2")
    load = staffing.company_load("t")
    row = next(o for o in load["owners"] if o["agent_id"] == lead)
    assert row["open"] == 4 and row["overloaded"] and row["money"] == {"EUR": 30.0}
    assert load["lead_cases_by_supplier"][0]["supplier"] == "sup-a"


def test_staffing_a_supplier_moves_its_cases_and_threads(clean_db):
    lead = _company()
    r = staffing.staff_supplier("t", "SUP-A", by="overseer", reason="r" * 40, expected_effect="due backlog of lead down")
    assert r["hired"] and len(r["moved"]) == 3
    owner = r["owner"]
    with session() as s:
        a = s.get(Agent, owner)
        assert a.role == "case_owner" and a.scope == {"customer": "t", "supplier": "sup-a"} and "SUP-A" in a.system_prompt
        assert {c.owner_agent_id for c in s.scalars(select(Case).where(Case.title.like("a%")))} == {owner}
        assert s.scalars(select(Case).where(Case.title == "b0")).one().owner_agent_id == lead
        assert {t.party_key: t.owner_agent_id for t in s.scalars(select(MailThread))} == {"sup-a": owner, "sup-b": lead}
        assert s.scalars(select(Message).where(Message.to_id == owner)).first() is not None
    assert roles.owner_for_supplier("t", "sup-A") == owner
    again = staffing.staff_supplier("t", "sup-a", by="overseer", reason="r" * 40, expected_effect="nothing more to move")
    assert not again["hired"] and again["moved"] == []
    back = staffing.release_owner(owner, by="overseer", reason="r" * 40)
    assert len(back["returned"]) == 3 and back["to"] == lead
    with session() as s:
        assert s.get(Agent, owner).status == "fired"


def test_clock_wakes_the_overseer_once_per_cooldown(clean_db, monkeypatch):
    _company()
    monkeypatch.setenv("OVERSEER_MAX_OPEN", "2")
    clock.reset_clock()
    clock.ensure_overseer()
    t0 = 1_000_000.0
    first = clock.tick(clock=t0)
    assert any(r.startswith("load:") for r in first)
    with session() as s:
        for m in s.scalars(select(Message).where(Message.to_id == "overseer")):
            m.read_at = now()
    assert clock.tick(clock=t0 + 60) == []  # same reason within its cool-down
    # the same owners still over the limit, no work waiting past the limit: not news, no new wake
    assert clock.tick(clock=t0 + 3700) == []
    # the periodic review comes on its own timer, whatever the other wakes did
    review = clock.tick(clock=t0 + 6 * 3600 + 1)
    assert [r for r in review if r.startswith("review:")] and not [r for r in review if r.startswith("load:")]
    with session() as s:
        for m in s.scalars(select(Message).where(Message.to_id == "overseer")):
            m.read_at = now()
    # an unread report (it never wakes anyone) does not hold the review back (D-045)
    messaging.send_message("lead-x", "overseer", "a report", kind="report")
    assert [r for r in clock.tick(clock=t0 + 12 * 3600 + 2) if r.startswith("review:")]
    with session() as s:
        for m in s.scalars(select(Message).where(Message.to_id == "overseer")):
            m.read_at = now()
    # a restart forgets nothing: the clock is read back from the event log
    clock.reset_clock()
    assert clock.tick() == []
    assert clock._load_key.get("load") and clock._last.get("load")


def test_agents_may_not_touch_evals_and_the_overseer_tests_first(clean_db):
    _company()
    clock.ensure_overseer()
    with pytest.raises(ToolError):
        guardrails.check_not_an_agent("overseer")
    guardrails.check_not_an_agent("system")
    with session() as s:
        lead = s.get(Agent, roles.account_lead_of("t"))
    with pytest.raises(ToolError, match="run_experiment"):
        guardrails.check_tested_before_change("overseer", lead, {"tier": "senior"}, ("tier",))
    from app.management.models import ExperimentRecord
    with session() as s:  # an experiment that did not say adopt does not allow the change (D-067)
        s.add(ExperimentRecord(agent_id=lead.id, candidate={"tier": "senior"},
                               result={"verdict": {"verdict": "inconclusive", "reasons": ["n=1"]}}))
    with pytest.raises(ToolError, match="did not say adopt"):
        guardrails.check_tested_before_change("overseer", lead, {"tier": "senior"}, ("tier",))
    with session() as s:
        s.add(ExperimentRecord(agent_id=lead.id, candidate={"tier": "senior"},
                               result={"verdict": {"verdict": "adopt", "reasons": []}}))
    assert guardrails.check_tested_before_change("overseer", lead, {"tier": "senior"}, ("tier",)) is not None
