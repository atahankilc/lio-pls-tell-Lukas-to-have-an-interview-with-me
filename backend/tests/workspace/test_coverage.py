import os
import time
from datetime import timedelta

from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, Event, Memory
from app.core.tools import ToolContext
from app.workspace import coverage, files, places, tools
from app.workspace.models import WorkspaceFile

from .conftest import make_scanned_pdf, make_text_pdf


def evs(kind):
    with session() as s:
        return [(e.customer_id, e.payload) for e in s.scalars(select(Event).where(Event.type == kind).order_by(Event.id))]


def setup_world(ws):
    customer, root, _ = ws
    places.reset()
    with session() as s:
        s.add(Agent(id="reader", name="r", title="t", role="analyst", system_prompt="x", scope={"customer": "testco"}))
    sup = root / "vendors" / "V-10_Alpha"
    sup.mkdir(parents=True)
    make_text_pdf(sup / "contract.pdf", ["Contract text " * 20, "Annex " * 20])
    make_scanned_pdf(sup / "scan.pdf", ["Scanned"])
    (root / "erp").mkdir()
    (root / "erp" / "orders.csv").write_text("po,qty\n1,10\n2,20\n")
    (root / "erp" / "stock.csv").write_text("part,qty\nA,1\n")
    (root / "notes.md").write_text("hello")
    files.scan(customer)
    return customer, root, ToolContext(agent_id="reader", customer_id="testco")


def group(cov, kind, gid):
    return next(g for g in cov[kind] if g["id"] == gid)


async def test_events_for_reads_and_loads(ws, fake_llm):
    _customer, root, ctx = setup_world(ws)
    await tools.read_document(ctx, tools.ReadDocumentArgs(path="vendors/V-10_Alpha/contract.pdf"))
    await tools.read_document(ctx, tools.ReadDocumentArgs(path="vendors/V-10_Alpha/contract.pdf"))
    await tools.read_document(ctx, tools.ReadDocumentArgs(path="vendors/V-10_Alpha/scan.pdf"))
    reads = evs("document.read")
    assert [cid for cid, _ in reads] == ["testco"] * 3
    first, again, scan = (p for _, p in reads)
    assert first == {"path": "vendors/V-10_Alpha/contract.pdf", "kind": "pdf", "place": "supplier:v-10", "pages": 2,
                     "via": "text", "cached": False, "first": True}
    assert again["cached"] and not again["first"]
    assert scan["via"] == "vision" and scan["first"]

    await tools.load_table(ctx, tools.LoadTableArgs(path="erp/orders.csv"))
    await tools.load_table(ctx, tools.LoadTableArgs(path="erp/orders.csv"))  # unchanged: no event
    await tools.load_table(ctx, tools.LoadTableArgs(path="erp/*.csv", table_name="erp_all"))
    loads = [p for _, p in evs("table.loaded")]
    assert loads == [
        {"table": "orders", "rows": 2, "files": 1, "source": "erp/orders.csv", "sheet": None,
         "place": "customer:testco", "reloaded": False},
        {"table": "erp_all", "rows": 3, "files": 2, "source": "erp/*.csv", "sheet": None,
         "place": "archive", "reloaded": False}]

    # A changed file reloads at the next query, and says so.
    p = root / "erp" / "orders.csv"
    p.write_text("po,qty\n1,10\n2,20\n3,30\n")
    os.utime(p, (time.time() + 5, time.time() + 5))
    await tools.sql(ctx, tools.SqlArgs(query="SELECT count(*) FROM orders"))
    reloaded = [p for _, p in evs("table.loaded")][2:]
    assert {r["table"] for r in reloaded} == {"orders", "erp_all"} and all(r["reloaded"] for r in reloaded)


async def test_nothing_is_recorded_in_dry_run(ws, fake_llm):
    customer, _root, _ = setup_world(ws)
    ctx = ToolContext(agent_id="reader", customer_id="testco", dry_run=True)
    await tools.read_document(ctx, tools.ReadDocumentArgs(path="vendors/V-10_Alpha/contract.pdf"))
    await tools.load_table(ctx, tools.LoadTableArgs(path="erp/orders.csv"))
    assert evs("document.read") == [] and evs("table.loaded") == []
    assert coverage.coverage(customer)["totals"]["read"] == 0


async def test_coverage_grows_and_marks_new_data(ws, fake_llm):
    customer, root, ctx = setup_world(ws)
    cov = coverage.coverage(customer)
    assert cov["totals"] == {"files": 5, "bytes": cov["totals"]["bytes"], "read": 0, "loaded": 0, "opened": 0,
                             "unseen": 0, "stale": 0, "understood": 0.0}
    assert {g["id"] for g in cov["folders"]} == {"erp", "(top)"}
    alpha = group(cov, "places", "supplier:v-10")
    assert alpha["name"] == "Alpha" and alpha["files"] == 2

    await tools.read_document(ctx, tools.ReadDocumentArgs(path="vendors/V-10_Alpha/contract.pdf"))
    await tools.load_table(ctx, tools.LoadTableArgs(path="erp/*.csv", table_name="erp_all"))
    cov = coverage.coverage(customer)
    t = cov["totals"]
    assert (t["read"], t["loaded"], t["opened"], t["understood"]) == (1, 2, 3, 0.6)
    erp = group(cov, "folders", "erp")
    assert erp["understood"] == 1.0 and erp["tables"] == [{"name": "erp_all", "rows": 3}]
    assert group(cov, "places", "supplier:v-10")["understood"] == 0.5
    [table] = cov["tables"]
    assert table["files"] == ["erp/orders.csv", "erp/stock.csv"] and table["place"] == "archive"

    # A data drop: one known file changes, one new file arrives. Pretend the first index was long ago.
    with session() as s:
        for f in s.scalars(select(WorkspaceFile)):
            f.first_seen -= timedelta(hours=1)
            f.last_changed -= timedelta(hours=1)
    p = root / "vendors" / "V-10_Alpha" / "contract.pdf"
    make_text_pdf(p, ["Contract text, amended " * 20])
    os.utime(p, (time.time() + 5, time.time() + 5))
    (root / "erp" / "receipts.csv").write_text("gr,qty\n9,1\n")
    files.scan(customer)
    cov = coverage.coverage(customer)
    assert cov["totals"]["files"] == 6
    assert cov["totals"]["stale"] == 1 and cov["totals"]["unseen"] == 2
    assert group(cov, "places", "supplier:v-10")["stale"] == 1
    assert group(cov, "folders", "erp")["unseen"] == 1

    # Reading the new version clears it.
    await tools.read_document(ctx, tools.ReadDocumentArgs(path="vendors/V-10_Alpha/contract.pdf"))
    assert coverage.coverage(customer)["totals"]["stale"] == 0


def test_coverage_counts_syncs_drops_and_knowledge(ws):
    customer, _root, _ = setup_world(ws)
    from app.core import events
    events.emit("workspace.synced", customer_id="testco", added=3, changed=1, removed=0)
    events.emit("workspace.synced", customer_id="testco", added=0, changed=0, removed=0)
    events.emit("workspace.synced", customer_id="elsewhere", added=9, changed=0, removed=0)
    with session() as s:
        s.add_all([Memory(agent_id=None, customer_id="testco", subject="kb", content="x"),
                   Memory(agent_id="reader", customer_id="testco", subject="m", content="y"),
                   Memory(agent_id="reader", customer_id="testco", subject="m2", content="z"),
                   Memory(agent_id="other", customer_id="elsewhere", subject="m", content="w")])
    cov = coverage.coverage(customer)
    assert cov["last_drop"]["added"] == 3 and cov["last_drop"]["changed"] == 1
    assert cov["last_sync"] >= cov["last_drop"]["at"]
    assert cov["knowledge"] == {"kb_entries": 1, "agent_memories": 2, "agents_with_memories": 1, "claims": 0, "indexed": 0}


async def test_coverage_route(ws):
    from httpx import ASGITransport, AsyncClient

    from app.main import app
    setup_world(ws)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/api/workspace/testco/coverage")
        assert r.status_code == 200 and r.json()["totals"]["files"] == 5
        assert (await c.get("/api/workspace/nope/coverage")).status_code == 404


async def test_backfill_takes_earlier_reads_from_the_cache(ws, fake_llm):
    customer, _root, _ = setup_world(ws)
    from app.workspace import documents
    await documents.read(customer, "vendors/V-10_Alpha/contract.pdf")  # a read from before opens existed
    assert coverage.coverage(customer)["totals"]["read"] == 0
    assert coverage.backfill_from_cache() == 1
    assert coverage.coverage(customer)["totals"]["read"] == 1
    assert coverage.backfill_from_cache() == 0  # once per customer
