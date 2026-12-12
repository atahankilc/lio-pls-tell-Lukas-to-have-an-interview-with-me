"""Step 3 (D-032): the common data model, detectors that open cases, short-lived workers."""
import json
from datetime import date

import pytest
from sqlalchemy import select

from app.core.db import session
from app.core.models import Case, Event
from app.core.tools import ToolContext, get_tool
from app.detect import detectors, mapping
from app.detect.models import DetectorFinding, WorkerRun
from app.knowledge.models import Document
from app.runtime import llm, registry
from app.runtime.registry import AgentSpec
from app.workspace import tables
from tests.workspace.conftest import fake_llm, ws  # noqa: F401  (fixtures)

TODAY = date(2026, 12, 12)

# Two order exports of the same company in different layouts, as they happen after a system change.
NEW_PO = ("po_number,po_line,supplier_id,material_id,quantity,unit_price,currency,order_date,requested_date,status\n"
          "PO-100,10,SUP-1,P-1,1000,4.65,EUR,2026-10-01,2026-12-20,open\n"
          "PO-101,10,SUP-1,P-2,500,2.00,EUR,2026-09-01,2026-10-01,closed\n"
          "PO-102,10,SUP-2,P-3,100,10.00,EUR,2026-11-01,2026-12-18,open\n")
OLD_PO = ("ebeln;ebelp;lifnr;matnr;menge;netpr;bedat;eindt;zzstat\n"
          "0000000090;00010;SUP-1;P-1;200;4,20;01.03.2025;01.04.2025;C\n")
GR = ("gr_number,gr_date,po_number,po_line,material_id,qty_received,delivery_note\n"
      "GR-1,2026-10-02,PO-101,10,P-2,400,DN-7\n"
      "GR-2,2026-12-01,PO-100,10,P-1,80,DN-8\n")
PRICES = "component_id,supplier,unit_price,currency\nP-1,SUP-1,4.20,EUR\nP-2,SUP-1,2.00,EUR\n"
SUPPLIERS = "supplier_id,name\nSUP-1,Alpha Metals\nSUP-2,Beta Plastics\n"

SELECTS = {
    "purchase_order_line": [
        ("po_new", "SELECT po_number AS order_no, CAST(po_line AS VARCHAR) AS line, supplier_id AS supplier, "
                   "material_id AS part, quantity, unit_price, NULL AS price_unit, currency, order_date, requested_date, "
                   "NULL AS promised_date, status, NULL AS confirmed FROM po_new"),
        ("po_old", "SELECT 'PO-' || CAST(CAST(ebeln AS BIGINT) AS VARCHAR) AS order_no, "
                   "CAST(CAST(ebelp AS INT) AS VARCHAR) AS line, lifnr AS supplier, matnr AS part, menge AS quantity, "
                   "num(netpr) AS unit_price, NULL AS price_unit, 'EUR' AS currency, dt(bedat) AS order_date, "
                   "dt(eindt) AS requested_date, NULL AS promised_date, "
                   "CASE zzstat WHEN 'C' THEN 'closed' ELSE 'open' END AS status, NULL AS confirmed FROM po_old")],
    "goods_receipt": [("gr", "SELECT gr_number AS receipt, po_number AS order_no, CAST(po_line AS VARCHAR) AS line, "
                             "material_id AS part, qty_received AS quantity, gr_date AS date, delivery_note, "
                             "NULL AS remark FROM gr")],
    "stock": [],
    "supplier": [("suppliers", "SELECT supplier_id AS supplier, name, NULL AS country, NULL AS category, "
                               "NULL AS currency FROM suppliers")],
    "part_price": [("prices", "SELECT component_id AS part, supplier, unit_price AS price, currency, NULL AS valid_from, "
                              "NULL AS valid_to, 'master' AS kind FROM prices")],
}


def _mapper(broken: bool = False):
    calls = {"n": 0}

    def answer(kw):
        if kw.get("name") != "map-entity":
            return "{}"
        calls["n"] += 1
        entity = kw["metadata"]["entity"]
        srcs = [{"table": t, "select_sql": q} for t, q in SELECTS.get(entity, [])]
        if broken and entity == "supplier" and "failed" not in kw["messages"][0]["content"]:
            srcs = [{"table": "suppliers", "select_sql": "SELECT no_such_column FROM suppliers"}]
        return json.dumps({"sources": srcs, "notes": []})
    return answer, calls


@pytest.fixture
def data(ws):  # noqa: F811
    customer, root, ctx = ws
    for name, body in {"po_new": NEW_PO, "po_old": OLD_PO, "gr": GR, "prices": PRICES, "suppliers": SUPPLIERS}.items():
        (root / f"{name}.csv").write_text(body)
        tables.load(customer, f"{name}.csv", table_name=name)
    return customer, root, ctx


async def test_mapping_unifies_two_export_layouts_and_checks_them(data, fake_llm):  # noqa: F811
    customer, _, _ = data
    fake_llm.text, calls = _mapper(broken=True)
    out = await mapping.refresh("testco")
    assert out["purchase_order_line"]["status"] == "ok" and out["purchase_order_line"]["rows"] == 4
    assert out["stock"]["status"] == "none"
    assert out["supplier"]["status"] == "ok"  # the broken SELECT was repaired on the second try
    rows = tables.fetch_dicts("testco", "SELECT order_no, line, unit_price, order_date, status FROM cv_purchase_order_line "
                                        "WHERE source = 'po_old'")
    assert rows == [{"order_no": "PO-90", "line": "10", "unit_price": 4.2, "order_date": date(2025, 3, 1),
                     "status": "closed"}]
    m = mapping.status("testco")["goods_receipt"]
    assert m.checks["joins_order_lines"] == 1.0
    n = calls["n"]
    assert (await mapping.refresh("testco")) == {"unchanged": True} and calls["n"] == n


async def test_detectors_open_cases_once_and_respect_dismissal(data, fake_llm, monkeypatch):  # noqa: F811
    customer, _, _ = data
    fake_llm.text, _ = _mapper()
    await mapping.refresh("testco")
    tables.write_derived("testco", "doc_delivery_note", ["delivery_note_number", "part_number", "quantity", "correction",
                                                         "source_path", "page", "quote"],
                         [("DN-8", "P-1", "8", "80 corrected to 8", "notes/dn8.jpg", 1, "Qty 8")],
                         source="t", note="t")
    registry.hire_agent(AgentSpec(name="Lead", title="Lead", role="account_lead", system_prompt="x",
                                  scope={"customer": "testco"}, id="lead-testco"), by="test")

    r = await detectors.run("testco", today=TODAY)
    assert r["errors"] == {}
    with session() as s:
        opened = {c.detector_key: c for c in s.scalars(select(Case))}
    assert "price:sup1:p1" in opened                       # 4.65 against 4.20
    assert "short:po101:10" in opened                      # closed with 400 of 500
    assert "note:dn8:p1" in opened                         # booked 80, the note says 8
    assert "contract_expiring" in r["skipped"]             # no contracts yet: skipped, with the reason
    c = opened["price:sup1:p1"]
    assert c.stage == "detected" and c.owner_agent_id == "lead-testco" and abs(c.value_amount - 450.0) < 0.01
    assert any(e["source"] == "detector:price_above_reference" for e in c.evidence)

    again = await detectors.run("testco", today=TODAY)
    assert again["new_cases"] == 0
    with session() as s:
        s.get(Case, opened["short:po101:10"].id).status = "dropped"
        s.get(Case, opened["short:po101:10"].id).resolution = "invalid"
    await detectors.run("testco", today=TODAY)
    with session() as s:
        assert s.get(Case, opened["short:po101:10"].id).status == "dropped"
        outcomes = {f.outcome for f in s.scalars(select(DetectorFinding).where(DetectorFinding.dedupe_key == "short:po101:10"))}
    assert "dismissed" in outcomes


async def test_new_cases_are_capped_largest_first(data, fake_llm, monkeypatch):  # noqa: F811
    fake_llm.text, _ = _mapper()
    await mapping.refresh("testco")
    registry.hire_agent(AgentSpec(name="Lead", title="Lead", role="account_lead", system_prompt="x",
                                  scope={"customer": "testco"}, id="lead-testco"), by="test")
    monkeypatch.setenv("DETECT_MAX_NEW", "1")
    r = await detectors.run("testco", today=TODAY)
    assert r["new_cases"] == 1 and r["deferred"] >= 1
    with session() as s:
        assert s.scalars(select(Case)).one().detector_key == "price:sup1:p1"  # 450 EUR beats 100 EUR


async def test_a_redefined_detector_does_not_mark_cases_gone(data, fake_llm):  # noqa: F811
    """Gone means the same check stopped finding it. After a redefinition, absence says nothing (D-035 lesson)."""
    from app.detect.models import Detector
    customer, root, _ = data
    fake_llm.text, _ = _mapper()
    await mapping.refresh("testco")
    registry.hire_agent(AgentSpec(name="Lead", title="Lead", role="account_lead", system_prompt="x",
                                  scope={"customer": "testco"}, id="lead-testco"), by="test")
    await detectors.run("testco", today=TODAY)
    with session() as s:
        case_id = s.scalars(select(Case).where(Case.detector_key == "price:sup1:p1")).one().id
        det = s.get(Detector, "price_above_reference")
        original_sql = det.sql
        det.sql = f"SELECT * FROM ({original_sql}) x WHERE false"  # a stricter definition finds nothing
        s.get(Case, case_id).wait_reason = f"supplier will answer; {detectors.GONE_NOTE}"  # an old run's note

    r = await detectors.run("testco", today=TODAY)
    assert r["gone"] == 0 and r["redefined"] == 1
    with session() as s:
        c = s.get(Case, case_id)
        assert detectors.GONE_NOTE not in c.wait_reason and c.wait_reason == "supplier will answer"
        assert "Withdrawn" in c.evidence[-1]["quote"]

    with session() as s:  # back to the definition that found it; now the data changes and the price is fixed
        s.get(Detector, "price_above_reference").sql = original_sql
    await detectors.run("testco", today=TODAY)
    (root / "prices.csv").write_text(PRICES.replace("P-1,SUP-1,4.20", "P-1,SUP-1,4.65"))
    tables.load(customer, "prices.csv", table_name="prices")
    r = await detectors.run("testco", today=TODAY)
    assert r["gone"] == 1 and r["redefined"] == 0
    with session() as s:
        assert detectors.GONE_NOTE in s.get(Case, case_id).wait_reason


def test_detectors_take_turns_for_new_cases():
    f = [{"detector": "late", "dedupe_key": f"l{i}", "amount": 1e6 - i} for i in range(10)]
    f += [{"detector": "price", "dedupe_key": "p1", "amount": 50.0}, {"detector": "price", "dedupe_key": "p2", "amount": 900.0}]
    assert detectors.pick_new(f, {"l0"}, 4) == {"l1", "l2", "p2", "p1"}


def test_parameters_are_numbers_only():
    assert "DATE '2026-12-12'" in detectors.render("x > {today} - {days}", {"days": 3}, TODAY)
    with pytest.raises(ValueError):
        detectors.render("{days}", {"days": "1; DROP TABLE x"}, TODAY)
    with pytest.raises(ValueError):
        detectors.render("{nope}", {}, TODAY)


async def test_workers_run_in_parallel_and_flag_invented_quotes(ws, monkeypatch):  # noqa: F811
    customer, _, ctx = ws
    with session() as s:
        s.add(Document(customer_id="testco", path="c/a.pdf", checksum="x", doc_type="contract", status="indexed",
                       text="Penalty: 0.5 % per week of delay, max 5 %."))

    async def fake(**kw):
        objective = kw["messages"][0]["content"]
        q = "0.5 % per week of delay" if "real" in objective else "2 % per day"
        return llm.LLMResult(text="", model="fake", cost_usd=0.001, stop_reason="tool_use", tool_calls=[
            {"id": "t1", "name": "submit_result", "input": {"fields": [
                {"name": "penalty", "value": "x", "source": "c/a.pdf", "quote": q}], "notes": ""}}])
    monkeypatch.setattr(llm, "call", fake)
    spawn = get_tool("spawn_workers")
    out = await spawn.fn(ToolContext(agent_id="lead", customer_id="testco"), spawn.args_model(tasks=[
        {"objective": "real clause", "output_fields": ["penalty"]},
        {"objective": "made up clause", "output_fields": ["penalty"]}]))
    assert out.count("status done") == 2 and "1 quote(s) NOT found" in out and "[quote not found in source]" in out
    with session() as s:
        runs = list(s.scalars(select(WorkerRun)))
        types = [e.type for e in s.scalars(select(Event))]
    assert len(runs) == 2 and sorted(r.unverified for r in runs) == [0, 1]
    assert types.count("worker.started") == 2 and types.count("worker.finished") == 2


def test_existing_account_lead_follows_the_role_template(clean_db):
    from app.core.models import Agent, Customer
    from app.runtime import roles
    with session() as s:
        s.add(Customer(id="testco", name="Test Co", workspace_path="/nowhere"))
    roles.ensure_account_lead("testco")
    registry.update_agent("lead-testco", {"tools": ["sql"]}, by="test")
    roles.sync_account_leads()
    with session() as s:
        assert "spawn_workers" in s.get(Agent, "lead-testco").tools



def test_a_closed_case_found_again_reopens_unless_it_was_a_duplicate(clean_db):
    from app.core.db import session
    from app.core.models import Case, Customer
    from app.detect import detectors
    with session() as s:
        s.add(Customer(id="t", name="T", workspace_path="/nowhere"))
        done = Case(customer_id="t", type="short_receipt", title="a", stage="closed", status="resolved",
                    resolution="credited", value_amount=10.0, detector_key="k1",
                    evidence=[{"source": "detector:d", "quote": "", "amount": 10.0}])
        dup = Case(customer_id="t", type="short_receipt", title="b", stage="closed", status="dropped",
                   resolution="duplicate", value_amount=10.0, detector_key="k2")
        s.add_all([done, dup])
        s.flush()
        ids = done.id, dup.id
    f = {"detector": "d", "amount": 20.0, "summary": "larger"}
    assert detectors._update(ids[0], f) == "updated"
    assert detectors._update(ids[1], f) == "unchanged"
    with session() as s:
        c = s.get(Case, ids[0])
        assert (c.stage, c.resolution, c.closed_at) == ("detected", "", None)


def test_an_owner_corrected_amount_is_not_reopened_by_the_same_finding(clean_db):
    """D-045: the owner corrected 28,350 to 14,280 and closed; the unchanged finding must not reopen it."""
    from app.core.db import session
    from app.core.models import Case, Customer
    from app.detect import detectors
    with session() as s:
        s.add(Customer(id="t", name="T", workspace_path="/nowhere"))
        known = Case(customer_id="t", type="price_above_contract", title="a", stage="closed", status="resolved",
                     resolution="contract_price_enforced", value_amount=14280.0, detector_key="k1",
                     evidence=[{"source": "detector:d", "quote": "", "amount": 28350.0}])
        legacy = Case(customer_id="t", type="price_above_contract", title="b", stage="closed", status="resolved",
                      resolution="contract_price_enforced", value_amount=14280.0, detector_key="k2",
                      evidence=[{"source": "detector:d", "quote": ""}])  # closed before amounts were recorded
        s.add_all([known, legacy])
        s.flush()
        ids = known.id, legacy.id
    f = {"detector": "d", "amount": 28350.0, "summary": "same"}
    assert detectors._update(ids[0], f) == "unchanged"
    assert detectors._update(ids[1], f) == "unchanged"  # records the amount once, does not reopen
    assert detectors._update(ids[1], f) == "unchanged"
    assert detectors._update(ids[1], {**f, "amount": 40000.0}) == "updated"  # a real growth still reopens
    with session() as s:
        assert s.get(Case, ids[0]).stage == "closed" and s.get(Case, ids[1]).stage == "detected"


def test_a_moved_deadline_is_stored_and_announced(clean_db):
    from sqlalchemy import select

    from app.core.db import session
    from app.core.models import Case, Customer, Event
    from app.detect import detectors
    with session() as s:
        s.add(Customer(id="t", name="T", workspace_path="/nowhere"))
        c = Case(customer_id="t", type="stock_shortage", title="a", stage="detected", status="open",
                 value_amount=10.0, detector_key="k1", owner_agent_id="lead-t")
        s.add(c)
        s.flush()
        cid = c.id
    assert detectors._update(cid, {"detector": "d", "amount": 10.0, "due_at": "2027-01-05"}) == "updated"
    assert detectors._update(cid, {"detector": "d", "amount": 10.0, "due_at": "2027-01-05"}) == "unchanged"
    with session() as s:
        assert s.get(Case, cid).deadline_at.date().isoformat() == "2027-01-05"
        e = s.scalars(select(Event).where(Event.type == "case.updated").order_by(Event.id.desc())).first()
    assert e.payload["deadline_at"].startswith("2027-01-0") and e.payload["case_id"] == cid
