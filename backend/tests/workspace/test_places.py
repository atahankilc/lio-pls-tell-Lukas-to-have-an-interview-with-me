import pytest
from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, Customer, Event
from app.core.tools import ToolContext
from app.workspace import files, places, tools

from .conftest import make_text_pdf


@pytest.fixture
def world(ws):
    customer, root, _ = ws
    places.reset()
    with session() as s:
        s.add(Agent(id="walker", name="w", title="t", role="analyst", system_prompt="x", scope={"customer": "testco"}))
    for folder, country in (("V-100_Alpha_Metals", "CZ"), ("V-200_Beta_Plastics", "VN")):
        d = root / "Lieferanten" / folder
        (d / "vertraege").mkdir(parents=True)
        (d / "stamm.csv").write_text(f"nr;name;land\n{folder[:5]};{folder[6:]};{country}\n")
        make_text_pdf(d / "vertraege" / "vertrag.pdf", ["Rahmenvertrag " + "Text " * 30])
    (root / "Lieferanten" / "uebersicht.csv").write_text("nr,name\nV-100,Alpha\nV-200,Beta\n")
    (root / "Einkauf").mkdir()
    (root / "Einkauf" / "bestellungen.csv").write_text("nr,menge\n1,10\n")
    return customer, root, ToolContext(agent_id="walker", customer_id="testco")


def evs(kind):
    with session() as s:
        return [e.payload for e in s.scalars(select(Event).where(Event.type == kind).order_by(Event.id))]


def location():
    with session() as s:
        return s.get(Agent, "walker").location


def test_party_folders_are_found_from_the_role_folder(world):
    customer, _root, _ = world
    p = places.party_of(customer, "Lieferanten/V-100_Alpha_Metals/vertraege/vertrag.pdf")
    assert (p.kind, p.key, p.name, p.folder, p.place) == (
        "supplier", "v-100", "Alpha Metals", "Lieferanten/V-100_Alpha_Metals", "supplier:v-100")
    assert places.country_of(customer, p) == "CZ"
    assert places.party_of(customer, "Lieferanten/uebersicht.csv") is None  # list of all suppliers
    assert places.party_of(customer, "Einkauf/bestellungen.csv") is None
    assert places.party_of(customer, "Lieferanten") is None


def test_a_layout_override_in_the_customer_profile(ws):
    customer, root, _ = ws
    (root / "partners" / "buy" / "Acme Parts Ltd").mkdir(parents=True)
    (root / "partners" / "buy" / "Acme Parts Ltd" / "a.pdf").write_bytes(b"%PDF")
    assert places.party_of(customer, "partners/buy/Acme Parts Ltd/a.pdf") is None
    with session() as s:
        s.get(Customer, "testco").profile = {"party_folders": {"partners/buy": "supplier"}}
    customer = files.get_customer("testco")
    p = places.party_of(customer, "partners/buy/Acme Parts Ltd/a.pdf")
    assert p.place == "supplier:acme-parts-ltd" and p.name == "Acme Parts Ltd"


def test_same_place_id_as_the_mail_module():
    service = pytest.importorskip("app.mail.service")
    for key in ("V-100", "SUP 0010", "Some Supplier GmbH"):
        assert places.place_id("supplier", key) == service.place_for("supplier", key, "c")


async def test_tools_move_the_agent_to_the_subject(world, fake_llm):
    _customer, _root, ctx = world
    await tools.read_document(ctx, tools.ReadDocumentArgs(path="Lieferanten/V-100_Alpha_Metals/vertraege/vertrag.pdf"))
    assert location() == "supplier:v-100"
    assert evs("place.discovered") == [{"place": "supplier:v-100", "kind": "supplier", "name": "Alpha Metals",
                                        "country": "CZ"}]

    await tools.load_table(ctx, tools.LoadTableArgs(path="Einkauf/bestellungen.csv"))
    assert location() == "customer:testco"

    await tools.load_table(ctx, tools.LoadTableArgs(path="Lieferanten/V-100_Alpha_Metals/stamm.csv"))
    assert location() == "supplier:v-100"
    assert len(evs("place.discovered")) == 1  # discovered once

    await tools.load_table(ctx, tools.LoadTableArgs(path="Lieferanten/*/stamm.csv"))
    assert location() == "archive"  # spans several suppliers
    await tools.sql(ctx, tools.SqlArgs(query="SELECT 1"))
    assert location() == "archive"

    await tools.read_document(ctx, tools.ReadDocumentArgs(path="Lieferanten/V-200_Beta_Plastics/vertraege/vertrag.pdf"))
    assert location() == "supplier:v-200"
    assert [e["place"] for e in evs("place.discovered")] == ["supplier:v-100", "supplier:v-200"]
    moves = [(e["from"], e["to"]) for e in evs("agent.moved")]
    assert moves[:3] == [("hq", "supplier:v-100"), ("supplier:v-100", "customer:testco"),
                         ("customer:testco", "supplier:v-100")]


async def test_dry_run_discovers_nothing(world, fake_llm):
    _customer, _root, _ = world
    ctx = ToolContext(agent_id="walker", customer_id="testco", dry_run=True)
    await tools.read_document(ctx, tools.ReadDocumentArgs(path="Lieferanten/V-100_Alpha_Metals/vertraege/vertrag.pdf"))
    assert evs("place.discovered") == []
