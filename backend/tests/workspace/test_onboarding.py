import json

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, Customer, Event, Message
from app.core.tools import ToolContext
from app.workspace import files, onboarding, sync, tables, tools
from app.workspace.cli import main as cli_main

from .demo_customer import build as build_demo


@pytest.fixture
def ceo(clean_db):
    with session() as s:
        s.add(Agent(id="ceo", name="Boss", title="CEO", role="ceo", system_prompt="x"))
    return "ceo"


def evs(kind):
    with session() as s:
        return [(e.customer_id, e.payload) for e in s.scalars(select(Event).where(Event.type == kind))]


def ceo_tasks():
    with session() as s:
        return [m.body for m in s.scalars(select(Message).where(Message.to_id == "ceo", Message.kind == "task"))]


async def test_onboard_a_folder_customer_and_staff_it_with_an_account_lead(ceo, tmp_path, monkeypatch):
    monkeypatch.setenv("WORKSPACE_DB_DIR", str(tmp_path / "duck"))
    sync.reset()
    made = build_demo(tmp_path / "nordholz")
    assert 10 <= len(made) <= 20
    r = await onboarding.onboard("nordholz", "Nordholz Möbelwerk", {"kind": "folder", "path": str(tmp_path / "nordholz")})
    assert r["files"] == len(made) and r["source"] == {"kind": "folder"} and not r["ceo_told"]
    assert r["account_lead"] == "lead-nordholz"  # D-028: a template hire, not a CEO task
    assert evs("customer.onboarded") == [("nordholz", {"name": "Nordholz Möbelwerk", "files": len(made),
                                                       "source": "folder", "by": "human"})]
    assert ceo_tasks() == []
    with session() as s:
        lead = s.get(Agent, "lead-nordholz")
        first = s.scalars(select(Message).where(Message.to_id == "lead-nordholz")).one()
    assert lead.role == "account_lead" and lead.scope == {"customer": "nordholz"} and "send_email" in lead.tools
    assert "Nordholz Möbelwerk" in lead.system_prompt and "{" not in lead.system_prompt
    assert first.kind == "task" and "account lead" in first.body
    with pytest.raises(onboarding.OnboardingError, match="already exists"):
        await onboarding.onboard("nordholz", "Again", {"kind": "folder", "path": str(tmp_path / "nordholz")})


async def test_demo_customer_works_with_the_generic_tools(clean_db, tmp_path, monkeypatch, fake_llm):
    """Nothing in the code knows this layout; the tools read it anyway."""
    monkeypatch.setenv("WORKSPACE_DB_DIR", str(tmp_path / "duck"))
    build_demo(tmp_path / "nordholz")
    await onboarding.onboard("nordholz", "Nordholz", {"kind": "folder", "path": str(tmp_path / "nordholz")})
    ctx = ToolContext(agent_id="a", customer_id="nordholz")
    customer = files.get_customer("nordholz")
    [orders] = tables.load(customer, "Einkauf/Bestellungen_2026.csv")
    types = {c["name"]: c["type"] for c in orders.columns}
    assert types["preis"] == "DOUBLE" and types["bestelldatum"] == "DATE" and types["menge"] == "BIGINT"
    [sheet, _] = tables.load(customer, "Lager/Bestand_KW50.xlsx")
    assert sheet.rows == 5 and any("Lagerbestand" in n for n in sheet.notes)
    out = await tools.read_document(ctx, tools.ReadDocumentArgs(
        path="Lieferanten/L-102_Krause_Beschlaege/Vertraege/Rahmenvertrag_L-102_2026.pdf"))
    assert "für das Kalenderjahr 2026 fest" in out and fake_llm.calls == []
    discovered = [p for _, p in evs("place.discovered")]
    assert discovered == [{"place": "supplier:l-102", "kind": "supplier", "name": "Krause Beschlaege", "country": "DE"}]
    joined = await tools.sql(ctx, tools.SqlArgs(
        query="SELECT b.artikelnr, max(b.preis) FROM bestellungen_2026 b GROUP BY 1 ORDER BY 1"))
    assert "A-2001 | 2.05" in joined


async def test_onboard_a_portal_customer_keeps_the_token_out_of_the_db(ceo, tmp_path, monkeypatch):
    import httpx

    from .conftest import FakePortal
    p = FakePortal()
    p.files = {"docs/a.csv": b"x;y\n1;2\n", "docs/b.pdf": b"%PDF"}
    monkeypatch.setattr(sync, "_transport", httpx.MockTransport(p.handler))
    monkeypatch.setenv("NEWCO_PORTAL_TOKEN", p.token)
    sync.reset()
    r = await onboarding.onboard("newco", "NewCo", {"kind": "portal", "url": "https://portal.test/",
                                                    "token_env": "NEWCO_PORTAL_TOKEN", "path": str(tmp_path / "nc")})
    assert r["files"] == 2 and (tmp_path / "nc" / "docs" / "a.csv").exists()
    with session() as s:
        c = s.get(Customer, "newco")
    assert c.profile == {"source": {"kind": "portal", "url": "https://portal.test", "token_env": "NEWCO_PORTAL_TOKEN"}}
    assert p.token not in json.dumps(c.profile) and p.token not in json.dumps([pl for _, pl in evs("customer.onboarded")])
    assert files.portal_config("newco") == ("https://portal.test", p.token)


@pytest.mark.parametrize("source, error", [
    ({"kind": "ftp"}, "source.kind"),
    ({"kind": "folder"}, "path is required"),
    ({"kind": "folder", "path": "/no/such/dir"}, "does not exist"),
    ({"kind": "portal", "url": "portal.test", "token_env": "X_TOKEN"}, "http"),
    ({"kind": "portal", "url": "https://p.test", "token_env": "lower"}, "environment variable"),
    ({"kind": "portal", "url": "https://p.test", "token_env": "UNSET_TOKEN_XYZ"}, "is not set"),
    ({"kind": "portal", "url": "https://p.test", "token_env": "X_TOKEN", "token": "s3cret"}, "never send the token"),
])
async def test_bad_requests_are_refused(clean_db, source, error):
    with pytest.raises(onboarding.OnboardingError, match=error):
        await onboarding.onboard("someco", "Some Co", source)
    with session() as s:
        assert s.get(Customer, "someco") is None


def test_migration_moves_the_old_convention_onto_the_row(clean_db, tmp_path, monkeypatch):
    monkeypatch.setenv("OLDCO_PORTAL_URL", "https://old.test/")
    monkeypatch.setenv("OLDCO_PORTAL_TOKEN", "t")
    files.add_customer("oldco", "Old", tmp_path)
    files.add_customer("plain", "Plain", tmp_path)
    assert files.portal_config("oldco") == ("", "")  # nothing on the row yet
    assert sorted(onboarding.migrate_sources()) == ["oldco", "plain"]
    assert onboarding.source_of(files.get_customer("oldco")) == {
        "kind": "portal", "url": "https://old.test", "token_env": "OLDCO_PORTAL_TOKEN"}
    assert onboarding.source_of(files.get_customer("plain")) == {"kind": "folder"}
    assert files.portal_config("oldco") == ("https://old.test", "t")
    assert onboarding.migrate_sources() == []  # once


async def test_http_route(ceo, tmp_path, monkeypatch):
    from app.main import app
    monkeypatch.setenv("WORKSPACE_DB_DIR", str(tmp_path / "duck"))
    build_demo(tmp_path / "demo")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        body = {"id": "nordholz", "name": "Nordholz", "source": {"kind": "folder", "path": str(tmp_path / "demo")}}
        r = await c.post("/api/customers", json=body)
        assert r.status_code == 201 and r.json()["files"] > 10
        assert (await c.post("/api/customers", json=body)).status_code == 409
        bad = {"id": "Bad Id", "name": "x", "source": {"kind": "folder", "path": str(tmp_path)}}
        assert (await c.post("/api/customers", json=bad)).status_code == 400
        assert (await c.get("/api/workspace/nordholz/coverage")).json()["totals"]["files"] > 10


def test_cli(ceo, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("WORKSPACE_DB_DIR", str(tmp_path / "duck"))
    build_demo(tmp_path / "demo")
    assert cli_main(["add-customer", "nordholz", "Nordholz", str(tmp_path / "demo")]) == 0
    assert "account lead lead-nordholz" in capsys.readouterr().out
    assert ceo_tasks() == []
