"""price_position and saving (D-043) on a small invented supplier: a contract price, a notice that starts above
it, an announced price, another supplier's price for the same part, and a year of orders."""
import json
from datetime import date

import pytest

from app.core.db import session
from app.core.models import Case, Customer
from app.core.tools import ToolContext, get_tool
from app.detect import negotiation
from app.workspace import tables
from tests.workspace.conftest import ws  # noqa: F401  (fixture)

TODAY = date(2026, 12, 12)


def _create(name: str, cols: str, rows: list[tuple]) -> None:
    tables.execute("testco", f"CREATE TABLE {name} ({cols})")
    for r in rows:
        tables.execute("testco", f"INSERT INTO {name} VALUES ({', '.join('?' for _ in r)})", params=list(r))


@pytest.fixture
def market(ws):  # noqa: F811
    _create("cv_supplier", "supplier VARCHAR, name VARCHAR, country VARCHAR, category VARCHAR, currency VARCHAR, source VARCHAR",
            [("NW-01", "Nordwind Castings", None, None, "EUR", "s"), ("KP-02", "Kestrel Plastics", None, None, "EUR", "s")])
    _create("cv_part_price", "part VARCHAR, supplier VARCHAR, price DOUBLE, currency VARCHAR, valid_from DATE, "
            "valid_to DATE, kind VARCHAR, source VARCHAR",
            [("PART-A", "NW-01", 2.00, "EUR", None, None, "master", "prices"),
             ("PART-A", "NW-01", 2.40, "EUR", "2027-01-01", None, "announced", "nw_price_list_2027"),
             ("PART-A", "KP-02", 2.15, "EUR", None, None, "master", "kp_quote")])
    _create("cv_purchase_order_line", "order_no VARCHAR, line VARCHAR, supplier VARCHAR, part VARCHAR, quantity DOUBLE, "
            "unit_price DOUBLE, price_unit DOUBLE, currency VARCHAR, order_date DATE, requested_date DATE, "
            "promised_date DATE, status VARCHAR, confirmed VARCHAR, source VARCHAR",
            [("O-1", "1", "NW-01", "PART-A", 6000, 2.1, None, "EUR", "2026-03-01", None, None, "closed", None, "po"),
             ("O-2", "1", "NW-01", "PART-A", 4000, 2.1, None, "EUR", "2026-09-01", None, None, "open", None, "po"),
             ("O-3", "1", "NW-01", "PART-A", 9000, 2.0, None, "EUR", "2025-06-01", None, None, "closed", None, "po"),
             ("O-4", "1", "NW-01", "PART-A", 500, 2.1, None, "EUR", "2026-10-01", None, None, "cancelled", None, "po")])
    tables.write_derived("testco", "doc_contract",
                         ["supplier", "contract_number", "clause", "kind", "summary", "part_number", "price", "currency",
                          "valid_from", "valid_to", "notice_period", "rate", "source_path", "page", "quote"],
                         [("Nordwind Castings GmbH", "K-1", "Price table", "price table", "PART-A at 2.00 EUR", "PART-A",
                           "2.00", "EUR", "2024-01-01", "2028-12-31", None, None, "nw/contract.pdf", "3", "PART-A 2,00"),
                          ("Nordwind Castings GmbH", "K-1", "Price adjustment", "Price adjustment",
                           "Prices may change once a year with 90 days notice, by at most 3 %", None, None, None, None,
                           None, "90 days", "3 %", "nw/contract.pdf", "4", "at most 3 %"),
                          ("Nordwind Castings GmbH", "K-1", "Price table", "price table", "PART-B at 9.00 EUR", "PART-B",
                           "9.00", "EUR", None, None, None, None, "nw/contract.pdf", "3", "PART-B"),
                          ("Nordwind Castings GmbH", "K-1", "Governing law", "Governing law", "German law", None, None,
                           None, None, None, None, None, "nw/contract.pdf", "9", "law")],
                         source="t", note="t")
    tables.write_derived("testco", "doc_supplier_notice",
                         ["supplier", "kind", "part_number", "change", "old_value", "new_value", "currency",
                          "effective_date", "response_deadline", "reason", "source_path", "page", "quote"],
                         [("Nordwind Castings", "price increase", "PART-A", "price", "2,10", "2,40", "EUR", "2027-01-01",
                           "2026-12-20", "energy costs", "nw/notice_2027.pdf", "1", "from 2,10 to 2,40")],
                         source="t", note="t")
    return "testco"


def test_the_brief_cites_contract_notice_volume_and_alternatives(market):
    p = negotiation.position("testco", "NW-01", "PART-A", TODAY)
    assert p["contract_price"]["price"] == 2.0 and p["contract_price"]["source"] == "nw/contract.pdf, page 3"
    clauses = {t["clause"] for t in p["contract_terms"]}
    assert "Price adjustment" in clauses and "Governing law" not in clauses
    assert all("PART-B" not in (t["text"] or "") for t in p["contract_terms"])  # another part's price row
    assert p["asked_increase"] == {"from": 2.1, "to": 2.4, "currency": "EUR", "effective": "2027-01-01",
                                   "respond_by": "2026-12-20", "reason": "energy costs", "source": "nw/notice_2027.pdf, page 1"}
    assert p["annual_volume"]["quantity"] == 10000  # the last 12 months, not cancelled, not the 2025 order
    assert p["increase_per_year"]["amount"] == 3000.0 and p["above_contract_per_year"]["amount"] == 4000.0
    assert p["other_suppliers"] == [{"supplier": "KP-02", "price": 2.15, "currency": "EUR", "kind": "master",
                                     "source": "cv_part_price (kp_quote)"}]
    assert "already moved above the contract" in p["arguments"][0]
    assert all("source" in x for k in ("contract_terms", "price_history", "other_suppliers") for x in p[k])


def test_saving_per_resolution(market):
    held = negotiation.saving("testco", "NW-01", "PART-A", "rejected_contract_held", today=TODAY)
    assert held["amount"] == 3000.0 and held["currency"] == "EUR"
    assert negotiation.saving("testco", "NW-01", "PART-A", "negotiated", 2.25, TODAY)["amount"] == 1500.0
    assert negotiation.saving("testco", "NW-01", "PART-A", "accepted_per_clause", today=TODAY)["amount"] == 0.0
    with pytest.raises(ValueError):
        negotiation.saving("testco", "NW-01", "PART-A", "negotiated", today=TODAY)


def test_missing_sources_are_named_as_gaps(ws):  # noqa: F811
    p = negotiation.position("testco", "NW-01", "PART-A", TODAY)
    assert p["asked_increase"] is None and len(p["gaps"]) >= 3
    assert negotiation.saving("testco", "NW-01", "PART-A", "rejected_contract_held", today=TODAY) is None


async def test_the_tool_reads_the_case(market):
    with session() as s:
        if s.get(Customer, "testco") is None:
            s.add(Customer(id="testco", name="Test Co"))
        c = Case(customer_id="testco", type="supplier_price_increase", title="t", subject={"supplier": "NW-01", "part": "PART-A"},
                 stage="detected", status="open")
        s.add(c)
        s.flush()
        cid = c.id
    out = json.loads(await get_tool("price_position").fn(ToolContext(agent_id="a", customer_id="testco"),
                                                         get_tool("price_position").args_model(case_id=cid)))
    assert out["asked_increase"]["to"] == 2.4


async def test_a_case_with_a_supplier_name_and_no_part_gets_every_notice_part(market):
    assert negotiation.resolve_supplier("testco", "Nordwind Castings GmbH")[0] == "NW-01"
    assert negotiation.split_parts("PART-A, PART-B; PART-C") == ["PART-A", "PART-B", "PART-C"]
    assert negotiation.notice_parts("testco", "NW-01", TODAY) == ["PART-A"]
    with session() as s:
        if s.get(Customer, "testco") is None:
            s.add(Customer(id="testco", name="Test Co"))
        c = Case(customer_id="testco", type="supplier_price_increase", title="t",
                 subject={"supplier_id": "Nordwind Castings GmbH", "contract": "K-1"}, stage="detected", status="open")
        s.add(c)
        s.flush()
        cid = c.id
    tool = get_tool("price_position")
    out = json.loads(await tool.fn(ToolContext(agent_id="a", customer_id="testco"), tool.args_model(case_id=cid)))
    assert out["supplier"] == "NW-01" and out["annual_volume"]["quantity"] == 10000
    with session() as s:
        case = s.get(Case, cid)
    assert negotiation.close_saving(case, "rejected_contract_held")["amount"] == 3000.0
