"""Seed detectors of version 4 on a small invented company: receipts against cancelled or unknown lines, stock below
safety stock, delivery terms and drawing revisions that differ, unclaimed late-delivery charges, and a contract end
that a draft amendment must not move."""
import json
from datetime import date
from types import SimpleNamespace

import pytest

from app.detect import detectors
from app.workspace import tables
from tests.workspace.conftest import ws  # noqa: F401  (fixture)

TODAY = date(2026, 12, 12)
SEED = {d["key"]: d for d in json.loads((detectors.SEEDS / "detectors.json").read_text())["detectors"]}

# order_no, line, supplier, part, quantity, unit_price, order_date, requested_date, promised_date, status
ORDERS = [
    ("O-1", "1", "NW-01", "PART-A", 100, 10.0, "2026-09-01", "2026-10-15", "2026-10-15", "cancelled"),
    ("O-2", "1", "NW-01", "PART-A", 1000, 2.0, "2026-08-01", "2026-09-25", "2026-10-01", "closed"),
    ("O-3", "1", "NW-01", "PART-A", 500, 2.0, "2026-08-01", "2026-10-01", "2026-10-01", "closed"),
    ("O-4", "1", "KP-02", "PART-B", 200, 1.5, "2026-11-01", "2026-12-15", "2026-12-15", "open"),
    ("O-5", "1", "KP-02", "PART-C", 100, 1.0, "2026-11-01", "2026-12-14", "2026-12-14", "open"),
    ("O-6", "1", "NW-01", "PART-A", 300, 2.0, "2026-11-20", "2027-01-10", None, "open"),
    ("O-7", "1", "KP-02", "PART-D", 40, 5.0, "2026-11-01", "2027-01-20", None, "open"),
    ("O-8", "1", "KP-02", "PART-D", 60, 5.0, "2026-12-05", "2027-01-25", None, "open"),
    ("O-9", "1", "KP-02", "PART-D", 80, 5.0, "2026-12-05", "2027-01-25", None, "open"),
    ("O-10", "1", "NW-01", "PART-E", 10, 5.0, "2026-12-01", "2027-02-01", None, "open"),
    ("O-11", "1", "KP-02", "PART-B", 50, 1.5, "2026-09-01", "2026-11-01", "2026-11-01", "closed"),
]
# receipt, order_no, line, part, quantity, date
RECEIPTS = [
    ("R-1", "O-1", "1", "PART-A", 50, "2026-11-01"),
    ("R-2", "O-2", "1", "PART-A", 1000, "2026-10-10"),
    ("R-3", "O-3", "1", "PART-A", 500, "2026-10-01"),
    ("R-9", None, None, "PART-X", 40, "2026-11-15"),
    ("R-10", "O-2", "7", "PART-A", 5, "2026-11-16"),
    ("R-11", "O-11", "1", "PART-B", 50, "2026-11-20"),
]
STOCK = [("PART-B", "L1", 30, 100), ("PART-B", "L2", 20, 100), ("PART-C", "L3", 10, 50)]
PRICES = [("PART-A", "NW-01", 2.0), ("PART-X", None, 3.0)]
SUPPLIERS = [("NW-01", "Nordwind Castings"), ("KP-02", "Kestrel Plastics")]

CONTRACT_COLS = ["supplier", "contract_number", "clause", "kind", "summary", "part_number", "price", "currency",
                 "valid_from", "valid_to", "notice_period", "rate", "source_path", "page", "quote"]
BASE, DRAFT, KP = "nw/contract_2020.pdf", "nw/contract_amendment_2_draft.pdf", "kp/supply_agreement.pdf"


def contract(sup, k, kind, summary, path, valid_from=None, valid_to=None, rate=None):
    return (sup, k, kind, kind, summary, None, None, None, valid_from, valid_to, None, rate, path, "1", summary)


CONTRACTS = [
    contract("Nordwind Castings GmbH", "K-1", "Term", "Runs from 2020-01-01 until 31 December 2026.", BASE,
             "2020-01-01", "31 December 2026"),
    contract("Nordwind Castings GmbH", "K-1", "Price table", "PART-A at 2.00 EUR.", BASE, "2020-01-01", "2028-12-31"),
    contract("Nordwind Castings GmbH", "K-1", "Delivery terms", "Deliveries EXW Nordwind plant (Incoterms 2020).", BASE),
    contract("Nordwind Castings GmbH", "K-1", "Late delivery", "Supplier pays 1 % of the value of the delayed quantity "
             "for each commenced week of delay, capped at 1.5 %.", BASE, rate="1 %"),
    contract("Nordwind Castings GmbH", "K-1", "Term", "The term is extended to 31 December 2029.", DRAFT,
             valid_to="31 December 2029"),
    contract("Nordwind Castings GmbH", "K-1", "Late delivery", "Late delivery: 0.1 % per commenced week.", DRAFT),
    contract("Kestrel Plastics Sp. z o.o.", "K-2", "Delivery terms", "Deliveries FCA Lodz (Incoterms 2020).", KP),
    contract("Kestrel Plastics Sp. z o.o.", "K-2", "Delay", "Supplier notifies delays without undue delay.", KP),
]
CONF_COLS = ["supplier", "order_number", "line", "part_number", "supplier_part_number", "quantity", "unit", "unit_price",
             "currency", "price_unit", "confirmed_date", "delivery_terms", "drawing_revision", "note", "source_path",
             "page", "quote"]


def conf(order, part, confirmed=None, terms=None, rev=None):
    return ("Kestrel Plastics" if part != "PART-A" else "Nordwind Castings", order, "10", part, None, None, None, None,
            None, None, confirmed, terms, rev, None, f"conf/{order}.pdf", "1", f"confirmation {order}")


CONFIRMATIONS = [
    conf("O-4", "PART-B", "2026-12-30", "DAP Hamburg"),        # later than the system plans, and another term
    conf("O-5", "PART-C", "2026-12-14", "FCA Lodz"),
    conf("O-6", "PART-A", None, "EXW Nordwind plant. DDP is not agreed."),
    conf("O-7", "PART-D", None, None, "Rev. C"),               # ordered before rev. C takes effect
    conf("O-8", "PART-D", None, None, "B"),                    # ordered after: rev. C was released
    conf("O-9", "PART-D", None, None, "C"),                    # correct
]
DIRECTIVES = [("Engineering", "New orders to rev. C only.", "PART-D", "2026-12-01", None, "C", "ecn/ecn-7.pdf", "1",
               "PART-D B -> C")]


def _create(customer: str, name: str, cols: str, rows: list[tuple]) -> None:
    tables.execute(customer, f"CREATE TABLE {name} ({cols})")
    for r in rows:
        tables.execute(customer, f"INSERT INTO {name} VALUES ({', '.join('?' for _ in r)})", params=list(r))


@pytest.fixture
def company(ws):  # noqa: F811
    _create("testco", "cv_purchase_order_line", "order_no VARCHAR, line VARCHAR, supplier VARCHAR, part VARCHAR, "
            "quantity DOUBLE, unit_price DOUBLE, price_unit DOUBLE, currency VARCHAR, order_date DATE, requested_date DATE, "
            "promised_date DATE, status VARCHAR, confirmed VARCHAR, source VARCHAR",
            [(o, li, s, p, q, pr, None, "EUR", od, rd, pd, st, None, "po") for o, li, s, p, q, pr, od, rd, pd, st in ORDERS])
    _create("testco", "cv_goods_receipt", "receipt VARCHAR, order_no VARCHAR, line VARCHAR, part VARCHAR, quantity DOUBLE, "
            "date DATE, delivery_note VARCHAR, remark VARCHAR, source VARCHAR",
            [(r, o, li, p, q, d, None, None, "gr") for r, o, li, p, q, d in RECEIPTS])
    _create("testco", "cv_stock", "part VARCHAR, lot VARCHAR, quantity DOUBLE, safety_stock DOUBLE, snapshot_date DATE, "
            "source VARCHAR", [(p, lot, q, ss, "2026-12-11", "stock") for p, lot, q, ss in STOCK])
    _create("testco", "cv_part_price", "part VARCHAR, supplier VARCHAR, price DOUBLE, currency VARCHAR, valid_from DATE, "
            "valid_to DATE, kind VARCHAR, source VARCHAR", [(p, s, pr, "EUR", None, None, "master", "prices")
                                                           for p, s, pr in PRICES])
    _create("testco", "cv_supplier", "supplier VARCHAR, name VARCHAR, country VARCHAR, category VARCHAR, currency VARCHAR, "
            "source VARCHAR", [(s, n, None, None, "EUR", "suppliers") for s, n in SUPPLIERS])
    tables.write_derived("testco", "doc_contract", CONTRACT_COLS, CONTRACTS, source="t", note="t")
    tables.write_derived("testco", "doc_order_confirmation", CONF_COLS, CONFIRMATIONS, source="t", note="t")
    tables.write_derived("testco", "doc_internal_directive", ["owner", "ask", "part_number", "due_date",
                                                              "affected_suppliers", "revision", "source_path", "page",
                                                              "quote"], DIRECTIVES, source="t", note="t")
    return "testco"


def run(key: str) -> dict[str, dict]:
    d = SEED[key]
    det = SimpleNamespace(key=key, case_type=d["case_type"], sql=d["sql"], params=d["params"])
    return {f["dedupe_key"]: f for f in detectors.run_detector("testco", det, TODAY)}


def test_seed_is_version_4_and_every_detector_renders():
    data = json.loads((detectors.SEEDS / "detectors.json").read_text())
    assert data["version"] >= 4
    for d in data["detectors"]:
        detectors.render(d["sql"], d["params"], TODAY)


def test_cancelled_line_with_receipts(company):
    f = run("cancelled_but_received")
    assert set(f) == {"cancelrcv:o1:1"}
    assert f["cancelrcv:o1:1"]["amount"] == 500.0 and f["cancelrcv:o1:1"]["supplier"] == "NW-01"


def test_receipts_without_an_order_line(company):
    f = run("receipt_without_order")
    assert set(f) == {"noorder:-:partx", "noorder:o2:parta"}
    assert f["noorder:-:partx"]["amount"] == 120.0 and "no order reference" in f["noorder:-:partx"]["summary"]
    assert f["noorder:o2:parta"]["amount"] == 10.0 and "no line 7" in f["noorder:o2:parta"]["summary"]


def test_stock_below_safety_when_supply_comes_too_late(company):
    f = run("stock_below_safety")
    # PART-B: 50 on hand, safety 100 (repeated per lot); the open line is planned for 15 Dec but confirmed for 30 Dec.
    # PART-C: 10 against 50, but 100 arrive on 14 Dec.
    assert set(f) == {"safety:partb"}
    assert f["safety:partb"]["amount"] == 75.0


def test_delivery_term_differs_from_contract_or_order(company):
    f = run("incoterm_mismatch")
    assert set(f) == {"incoterm:kp02:fca", "incoterm:nw01:ddp"}
    assert f["incoterm:kp02:fca"]["amount"] == 300.0 and "DAP" in f["incoterm:kp02:fca"]["title"]
    assert "reject DDP" in f["incoterm:nw01:ddp"]["summary"] and f["incoterm:nw01:ddp"]["amount"] == 600.0


def test_drawing_revision_not_the_released_one(company):
    f = run("drawing_revision_mismatch")
    assert set(f) == {"drawrev:kp02:partd:c", "drawrev:kp02:partd:b"}
    assert f["drawrev:kp02:partd:c"]["amount"] == 200.0 and f["drawrev:kp02:partd:c"]["order_no"] == "O-7"
    assert f["drawrev:kp02:partd:b"]["amount"] == 300.0 and f["drawrev:kp02:partd:b"]["order_no"] == "O-8"


def test_late_delivery_charge_from_the_signed_clause_with_cap(company):
    f = run("late_delivery_penalty_unclaimed")
    # O-2 arrived 9 days after the promised date: 2 commenced weeks at 1 % = 2 %, capped at 1.5 % of 2,000 EUR.
    # The draft amendment's 0.1 % does not count; KP-02 has no rate, so its late receipt is not a finding.
    assert set(f) == {"latepen:nw01"}
    assert abs(f["latepen:nw01"]["amount"] - 30.0) < 0.01 and f["latepen:nw01"]["order_no"] == "O-2"


def test_contract_end_ignores_a_draft_extension_and_price_rows(company):
    f = run("contract_expiring")
    assert set(f) == {"contract:k1"}
    c = f["contract:k1"]
    assert c["due_at"] == "2026-12-31" and c["amount"] == 650.0 and c["supplier"] == "NW-01"  # O-6 and O-10 run past the end
