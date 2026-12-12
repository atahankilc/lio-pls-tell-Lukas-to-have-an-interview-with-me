"""stockout_projection (D-042) on a small invented company: a plan revision that replaces an older one, a
two-level bill of materials, a part used by two products, a shipment that matches an open order line (no double
count) and one that brings its own quantity, and a stale stock snapshot."""
import json
from datetime import date
from types import SimpleNamespace

import pytest

from app.detect import detectors
from app.workspace import tables
from tests.workspace.conftest import ws  # noqa: F401  (fixture)

TODAY = date(2026, 12, 12)  # a Saturday; the snapshot is from Friday, the projection starts Saturday
SEED = {d["key"]: d for d in json.loads((detectors.SEEDS / "detectors.json").read_text())["detectors"]}

# product, name, weekly_units, std_cost, currency
PRODUCTS = [("PUMP-S", "Small pump", 500, 100.0, "EUR"), ("PUMP-L", "Large pump", 250, 200.0, "EUR")]
# product, quantity, period_start, period_end, revision: W51 replaces W50 for the week of 14 Dec
PLAN = [("PUMP-S", 500, "2026-12-14", "2026-12-20", "2026-W50"), ("PUMP-S", 1000, "2026-12-14", "2026-12-20", "2026-W51")]
# parent, child, quantity_per
BOM = [("PUMP-S", "ASM-1", 1), ("ASM-1", "PART-M", 2), ("PUMP-L", "PART-M", 4), ("PUMP-S", "PART-H", 1),
       ("PUMP-L", "PART-H", 1), ("PUMP-L", "PART-K", 1),
       ("PART-H", "PART-Z", 2)]  # PART-Z is fitted by PART-H's supplier: never stocked or ordered here
# part, quantity, safety_stock
STOCK = [("PART-M", 2000, 500), ("PART-H", 10000, 100), ("PART-K", 300, 0), ("PART-Z", 0, 0)]
# order_no, line, supplier, part, quantity, unit_price, promised_date
ORDERS = [("O-1", "1", "SUP-A", "PART-M", 3000, 3.0, "2026-12-15")]
# shipment, eta, supplier, part, quantity, order_refs, status, updated_at: SH-1 is in two sources and carries O-1,
# so it moves O-1 to 22 Dec and its quantity does not count again; SH-2 has no order and brings PART-K itself.
SHIPMENTS = [("SH-1", "2026-12-22", "SUP-A", None, None, "O-1", None, None),
             ("SH-1", "2026-12-22", "SUP-A", "PART-M", 3000, "O-1; O-9", "in_transit", "2026-12-11"),
             ("SH-2", "2026-12-21", "SUP-B", "PART-K", 800, None, "in_transit", "2026-12-11"),
             ("SH-3", "2026-12-14", "SUP-B", "PART-M", 9000, None, "cancelled", "2026-12-10")]


def _create(name: str, cols: str, rows: list[tuple]) -> None:
    tables.execute("testco", f"CREATE TABLE {name} ({cols})")
    for r in rows:
        tables.execute("testco", f"INSERT INTO {name} VALUES ({', '.join('?' for _ in r)})", params=list(r))


@pytest.fixture
def company(ws):  # noqa: F811
    _create("cv_product", "product VARCHAR, name VARCHAR, weekly_units DOUBLE, std_cost DOUBLE, currency VARCHAR, "
            "source VARCHAR", [(*p, "products") for p in PRODUCTS])
    _create("cv_production_plan", "product VARCHAR, quantity DOUBLE, period_start DATE, period_end DATE, revision VARCHAR, "
            "source VARCHAR", [(*p, "plan") for p in PLAN])
    _create("cv_bom", "parent VARCHAR, child VARCHAR, quantity_per DOUBLE, valid_from DATE, valid_to DATE, source VARCHAR",
            [(p, c, q, None, None, "bom") for p, c, q in BOM])
    _create("cv_stock", "part VARCHAR, lot VARCHAR, quantity DOUBLE, safety_stock DOUBLE, snapshot_date DATE, "
            "source VARCHAR", [(p, "L1", q, ss, "2026-12-11", "stock") for p, q, ss in STOCK])
    _create("cv_purchase_order_line", "order_no VARCHAR, line VARCHAR, supplier VARCHAR, part VARCHAR, quantity DOUBLE, "
            "unit_price DOUBLE, price_unit DOUBLE, currency VARCHAR, order_date DATE, requested_date DATE, "
            "promised_date DATE, status VARCHAR, confirmed VARCHAR, source VARCHAR",
            [(o, li, s, p, q, pr, None, "EUR", "2026-11-01", pd, pd, "open", None, "po") for o, li, s, p, q, pr, pd in ORDERS])
    _create("cv_goods_receipt", "receipt VARCHAR, order_no VARCHAR, line VARCHAR, part VARCHAR, quantity DOUBLE, "
            "date DATE, delivery_note VARCHAR, remark VARCHAR, source VARCHAR", [])
    _create("cv_inbound_shipment", "shipment VARCHAR, eta DATE, supplier VARCHAR, part VARCHAR, quantity DOUBLE, "
            "mode VARCHAR, order_refs VARCHAR, etd DATE, status VARCHAR, updated_at DATE, source VARCHAR",
            [(sh, eta, sup, p, q, "sea", refs, None, st, up, "ships") for sh, eta, sup, p, q, refs, st, up in SHIPMENTS])
    tables.write_derived("testco", "doc_order_confirmation",
                         ["supplier", "order_number", "line", "part_number", "confirmed_date", "source_path", "page", "quote"],
                         [], source="t", note="t")
    return "testco"


def run(today: date = TODAY, **params) -> dict[str, dict]:
    d = SEED["stockout_projection"]
    det = SimpleNamespace(key=d["key"], case_type=d["case_type"], sql=d["sql"], params={**d["params"], **params})
    return {f["dedupe_key"]: f for f in detectors.run_detector("testco", det, today)}


def test_part_used_by_two_products_runs_out_before_its_shipment(company):
    f = run()
    # PART-M: W51 plans 200 small pumps a day (2 each through ASM-1) plus 50 large pumps (4 each) = 600 a day.
    # 2,000 on hand: below safety (500) on 16 Dec, out on 17 Dec. O-1 arrives with SH-1 on 22 Dec, not on 15 Dec,
    # and SH-1's own 3,000 do not count again. With the older W50 revision it would last until 21 Dec.
    assert set(f) == {"stockout:partm"}  # not PART-Z: nobody here stocks, orders or receives it
    m = f["stockout:partm"]
    assert m["due_at"] == "2026-12-17" and "out on 17 Dec 2026" in m["summary"] and "below safety stock on 16 Dec" in m["summary"]
    # Over the 28 days the pumps use 9,000 PART-M against 2,000 on hand plus 3,000 from O-1: short by 4,000 at the
    # end. Value per unit of PART-M: (2,500 x 100 + 1,000 x 200) EUR of pumps need 9,000 of it, so 50 EUR: 200,000 EUR.
    assert m["currency"] == "EUR" and abs(m["amount"] - 200000) < 1 and "short by 4000" in m["summary"]
    assert "Small pump" in m["summary"] and "Large pump" in m["summary"] and m["supplier"] == "SUP-A"
    # inside the released plan: said so, with the plan's period and source, and no projection wording
    assert m["summary"].startswith("Within the released production plan (14 Dec to 20 Dec 2026, plan).")
    assert "beyond" not in m["title"] and "standing build rate" not in m["summary"]
    assert "plan plan covers 2026-12-14 to 2026-12-20" in m["evidence"]


def test_a_shipment_with_its_own_quantity_keeps_a_part_in_stock(company):
    # PART-K: 50 a day for the large pump (1,000 over the horizon), 300 on hand would run out on 22 Dec;
    # SH-2 brings 800 on 21 Dec.
    assert "stockout:partk" not in run()
    tables.execute("testco", "DELETE FROM cv_inbound_shipment WHERE shipment = 'SH-2'")
    k = run()["stockout:partk"]
    assert k["due_at"] == "2026-12-22" and k["amount"] == 140000.0  # short by 700 at 200 EUR of pump per unit
    # 22 Dec is after the plan's end (20 Dec): the finding says the date comes from the standing rate, and which
    assert k["title"] == "PART-K runs out on 22 Dec 2026 (beyond the released plan)"
    assert k["summary"].startswith("The released production plan covers 14 Dec to 20 Dec 2026 (plan); at its end 50 "
                                   "are left against safety stock 0. After 20 Dec this is a projection at the standing "
                                   "build rate (Large pump 250 a week, from products), not a released plan.")
    assert "at its end 50 on hand vs safety stock 0; after it standing rate Large pump 250 a week" in k["evidence"]


def test_breaches_far_past_the_plan_are_not_reported(company):
    tables.execute("testco", "DELETE FROM cv_inbound_shipment WHERE shipment = 'SH-2'")
    assert "stockout:partk" in run(max_days_past_plan=2)  # 22 Dec is 2 days past the plan's end
    assert "stockout:partk" not in run(max_days_past_plan=1)
    assert "stockout:partm" in run(max_days_past_plan=0)  # inside the plan: always reported


def test_without_a_plan_everything_is_called_a_projection(company):
    tables.execute("testco", "DELETE FROM cv_production_plan")
    m = run(max_days_past_plan=28)["stockout:partm"]
    assert m["title"].endswith("(beyond the released plan)")
    assert m["summary"].startswith("No released production plan covers the coming weeks: this is a projection at the "
                                   "standing build rate (Large pump 250 a week, Small pump 500 a week, from products).")


def test_a_stale_snapshot_gives_no_findings(company):
    assert run(date(2027, 1, 30)) == {}


def test_seed_is_version_6_and_renders():
    data = json.loads((detectors.SEEDS / "detectors.json").read_text())
    assert data["version"] >= 6 and SEED["stockout_projection"]["params"]["max_days_past_plan"] >= 0
    detectors.render(SEED["stockout_projection"]["sql"], SEED["stockout_projection"]["params"], TODAY)
