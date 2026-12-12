"""A late order whose goods already left the supplier is watched, not chased (user, D-061)."""
from datetime import date, timedelta

from app.detect import detectors
from app.runtime import cases

TODAY = date(2026, 12, 12)

SHIPMENTS = [
    # order A: all of it on a ship that left in November (part and quantity on one row, the order on another)
    {"shipment": "S1", "etd": "2026-11-07", "eta": "2026-12-15", "part": None, "quantity": None, "order_refs": "A"},
    {"shipment": "S1", "etd": "2026-11-07", "eta": "2026-12-15", "part": "P-1", "quantity": 100.0, "order_refs": None},
    # order B: only 40 of 100 left; order C: a second shipment still to depart; order D: nothing says which part
    {"shipment": "S2", "etd": "2026-11-10", "eta": "2026-12-20", "part": "P-2", "quantity": 40.0, "order_refs": "B"},
    {"shipment": "S3", "etd": "2026-11-10", "eta": "2026-12-20", "part": "P-3", "quantity": None, "order_refs": "C"},
    {"shipment": "S4", "etd": "2026-12-20", "eta": "2027-01-20", "part": "P-3", "quantity": None, "order_refs": "C"},
    {"shipment": "S5", "etd": "2026-11-10", "eta": "2026-12-20", "part": None, "quantity": None, "order_refs": "D|E"},
]
ORDERS = [{"order_no": "A", "part": "P-1", "quantity": 100.0}, {"order_no": "B", "part": "P-2", "quantity": 100.0},
          {"order_no": "C", "part": "P-3", "quantity": 10.0}, {"order_no": "D", "part": "P-4", "quantity": 10.0}]


def _data(monkeypatch):
    from app.workspace import tables
    monkeypatch.setattr(detectors, "_usable", lambda *_: "")
    monkeypatch.setattr(tables, "fetch_dicts", lambda _c, sql: SHIPMENTS if "inbound_shipment" in sql else ORDERS)


def test_only_orders_wholly_on_departed_ships_are_handed_over(monkeypatch):
    _data(monkeypatch)
    late = [{"case_type": "late_or_unconfirmed_order", "order_no": o, "part": p, "summary": "late"}
            for o, p in (("A", "P-1"), ("B", "P-2"), ("C", "P-3"), ("D", "P-4"))]
    detectors.mark_handed_over("t", late, TODAY)
    assert [bool(f.get("handed_over")) for f in late] == [True, False, False, False]
    assert late[0]["handed_over"] == {"shipments": ["S1"], "eta": "2026-12-15"}
    assert "cannot speed this up" in late[0]["summary"]


def test_a_watched_case_sleeps_until_its_date_and_others_stay_capped():
    far = cases.now() + timedelta(days=3)
    assert cases.cap_schedule(far, "watch") == (far, False)
    assert cases.cap_schedule(far, "supplier")[1] is True
    assert cases.derive_status("awaiting", "watch", "") == "watch"


def test_handed_over_moves_a_case_to_watch_but_not_from_under_a_person(clean_db):
    from app.core.db import session
    from app.core.models import Case, Customer
    with session() as s:
        s.add(Customer(id="t", name="T", workspace_path="/nowhere"))
        free = Case(customer_id="t", type="late_or_unconfirmed_order", title="a", stage="awaiting",
                    waiting_on="supplier", status="waiting_supplier", next_action="chase")
        busy = Case(customer_id="t", type="late_or_unconfirmed_order", title="b", stage="executing",
                    waiting_on="customer", status="waiting_customer", next_action="wait for Felix")
        s.add_all([free, busy])
        s.flush()
        ids = free.id, busy.id
    f = {"detector": "d", "handed_over": {"shipments": ["S1"], "eta": "2026-12-15"}, "due_at": "2026-12-06"}
    assert detectors.to_watch(ids[0], f) and detectors.to_watch(ids[1], f)
    assert not detectors.to_watch(ids[0], f)  # once
    with session() as s:
        a, b = s.get(Case, ids[0]), s.get(Case, ids[1])
        assert (a.stage, a.waiting_on, a.status) == ("awaiting", "watch", "watch")
        assert a.next_action_at.date() == date(2026, 12, 15)
        assert (b.waiting_on, b.stage) == ("customer", "executing")
        assert "S1" in b.next_action and "wait for Felix" in b.next_action


def test_a_terms_mismatch_carries_no_amount():
    f = [{"case_type": "terms_mismatch", "amount": 500.0, "currency": "EUR", "summary": "Incoterm differs"}]
    detectors.drop_order_value(f)
    assert f[0]["amount"] is None and "order value 500.00 EUR" in f[0]["summary"]


def test_a_supplier_date_is_kept_but_bounded_and_other_waits_stay_near():
    monday = cases.now() + timedelta(days=2)
    assert cases.cap_schedule(monday, "supplier", "“We will reply on Monday 14 December.”") == (monday, False)
    assert cases.cap_schedule(monday, "supplier", "")[1] is True  # no date of theirs: stays near
    assert cases.cap_schedule(monday, "customer", "Maren said Monday")[1] is True  # people at the customer: near
    far, moved = cases.cap_schedule(cases.now() + timedelta(days=30), "supplier", "next quarter")
    assert moved and far <= cases.now() + cases.SUPPLIER_DATE_MAX


def test_a_wait_on_the_customer_sleeps_until_reply_follow_up_or_their_date(clean_db):
    from app.core.db import session
    from app.core.models import Case, Customer
    from app.mail.models import MailMessage, MailThread
    with session() as s:
        s.add(Customer(id="t", name="T", workspace_path="/nowhere"))
        c = Case(customer_id="t", type="x", title="a", stage="awaiting", waiting_on="customer", status="waiting_customer")
        s.add(c)
        s.flush()
        th = MailThread(customer_id="t", counterpart_address="p@c.example", kind="customer", case_id=c.id, subject="q")
        s.add(th)
        s.flush()
        s.add(MailMessage(thread_id=th.id, direction="out", from_address="us", to_address="p@c.example", subject="q",
                          text="?", at=cases.now()))
        cid = c.id
    later = cases.now() + timedelta(hours=2)
    at, moved = cases.cap_schedule(later, "customer", "", cid)  # our open question: its follow-up time
    assert moved and at == cases.question_due(cid)
    assert cases.cap_schedule(later, "customer", "Raj: Receiving reports tomorrow")[0] == later  # their date
    assert cases.cap_schedule(later, "customer", "")[1] is True  # no date, no question: stays near
