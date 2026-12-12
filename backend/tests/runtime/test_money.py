"""Money at risk, claimed and recovered (D-060), and late orders valued by the shortage they cause."""
from app.core.models import Case
from app.detect.detectors import value_late_orders
from app.runtime import money
from tests.mail.test_mail import world  # noqa: F401  (fixture)


def test_amounts_are_found_in_the_forms_people_write():
    assert money.stated_in("We credit USD 461,792 for the 93 lines.", 461792)
    assert money.stated_in("Gutschrift über 461.792,00 EUR", 461792)
    assert money.stated_in("credit 450.00", 450)
    assert not money.stated_in("credit 1450.00", 450)
    assert not money.stated_in("credit 450.5", 450)


def test_only_recovered_money_counts_when_a_case_closes():
    closed_by_decision = Case(stage="closed", resolution="rescheduled", value_amount=1_000_000, value_currency="CNY",
                              closing_proof={"kind": "decision"})
    recovered = Case(stage="closed", resolution="corrected", value_amount=900, value_currency="EUR",
                     closing_proof={"kind": "recovery", "recovered": {"amount": 600, "currency": "EUR"}})
    led = money.ledger([closed_by_decision, recovered])
    assert led["recovered"] == {"EUR": 600.0} and led["cases"]["recovered"] == 1
    assert led["at_risk"] == {} and led["claimed"] == {}


def test_a_late_order_carries_the_shortage_it_causes_not_its_order_value():
    findings = [
        {"case_type": "late_or_unconfirmed_order", "order_no": "A", "part": "P-1, P-2", "amount": 900.0,
         "currency": "CNY", "summary": "late"},
        {"case_type": "late_or_unconfirmed_order", "order_no": "B", "part": "P-1", "amount": 100.0, "currency": "CNY",
         "summary": "late"},
        {"case_type": "late_or_unconfirmed_order", "order_no": "C", "part": "P-9", "amount": 50.0, "currency": "CNY",
         "summary": "late"},
        {"case_type": "stock_shortage", "part": "p1", "amount": 300.0, "currency": "EUR", "title": "P-1 runs out"},
    ]
    value_late_orders(findings, shortage_ran=True)
    a, b, c = findings[:3]
    assert (a["amount"], a["currency"], a["order_value"]) == (300.0, "EUR", 900.0) and "P-1 runs out" in a["summary"]
    assert b["amount"] is None and "counted on order A" in b["summary"]  # never twice
    assert c["amount"] is None and "no stock-out is projected" in c["summary"] and "order value 50.00 CNY" in c["summary"]


async def test_cases_closed_on_our_notice_alone_are_reopened(world):  # noqa: F811
    from app.core.db import session
    from app.core.models import now
    agent, _ = world
    with session() as s:
        c = Case(customer_id="testco", type="price_above_contract", title="t", summary="enforced, told the supplier",
                 stage="closed", status="resolved", resolution="contract_price_enforced", closed_at=now(),
                 owner_agent_id=agent.id, value_amount=450.0, value_currency="EUR",
                 closing_proof={"kind": "decision_and_notice", "decision_id": 1, "notice_email_id": 9})
        held = Case(customer_id="testco", type="supplier_price_increase", title="t2", summary="s", stage="closed",
                    status="resolved", resolution="rejected_contract_held", owner_agent_id=agent.id,
                    closing_proof={"kind": "decision_and_notice", "notice_email_id": 8})
        s.add_all([c, held])
        s.flush()
        cid, hid = c.id, held.id
    assert [r["case_id"] for r in money.reopen_unrecovered("testco")] == [cid]  # dry run changes nothing
    with session() as s:
        assert s.get(Case, cid).stage == "closed"
    money.reopen_unrecovered("testco", apply=True)
    with session() as s:
        c, held = s.get(Case, cid), s.get(Case, hid)
        assert (c.stage, c.status, c.resolution, c.waiting_on) == ("awaiting", "waiting_supplier", "", "supplier")
        assert c.evidence[-1]["source"] == "reopened:D-060" and "mail #9" in c.evidence[-1]["quote"]
        assert held.stage == "closed"  # rejecting an increase brings nothing back; it stays closed
    assert money.reopen_unrecovered("testco") == []


async def test_open_cases_are_revalued_from_the_latest_shortages(world):  # noqa: F811
    from app.core.db import session
    from app.detect.models import DetectorFinding
    from app.detect.revalue import revalue_open
    agent, _ = world
    with session() as s:
        late = [Case(customer_id="testco", type="late_or_unconfirmed_order", title=f"Order {o} late", summary="s",
                     stage="awaiting", status="open", owner_agent_id=agent.id, value_amount=v, value_currency="CNY",
                     subject={"order_no": o, "part": p}) for o, p, v in (("A", "P-1", 900.0), ("B", "P-1", 100.0))]
        terms = Case(customer_id="testco", type="terms_mismatch", title="Incoterm", summary="s", stage="awaiting",
                     status="open", owner_agent_id=agent.id, value_amount=5000.0, value_currency="USD")
        s.add_all([*late, terms, DetectorFinding(
            customer_id="testco", run_id="r1", detector="stockout_projection", dedupe_key="stockout:p1",
            amount=300.0, currency="EUR",
            data={"case_type": "stock_shortage", "part": "P-1", "amount": 300.0, "currency": "EUR",
                  "title": "P-1 runs out"})])
        s.flush()
        ids = [c.id for c in late] + [terms.id]
    assert len(revalue_open("testco")) == 3
    with session() as s:
        assert s.get(Case, ids[0]).value_amount == 900.0  # dry run
    revalue_open("testco", apply=True)
    with session() as s:
        a, b, t = (s.get(Case, i) for i in ids)
        assert (a.value_amount, a.value_currency) == (300.0, "EUR") and b.value_amount is None and t.value_amount is None
        assert a.evidence[-1]["source"] == "revalued:D-060" and "900.00 CNY" in a.evidence[-1]["quote"]
    assert revalue_open("testco") == []  # done once
