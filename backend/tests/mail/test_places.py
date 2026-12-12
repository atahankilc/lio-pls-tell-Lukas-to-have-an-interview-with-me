"""Supplier places are named from the workspace, never after a person."""
import pytest
from sqlalchemy import select

from app.core.db import session
from app.core.events import emit
from app.core.models import Customer, Event
from app.mail import places, service
from tests.mail.test_mail import call, ctx, world  # noqa: F401  (fixture)

CONTACT = "anna@north-crates.test"


@pytest.fixture
def ws(world, monkeypatch):  # noqa: F811
    """The test customer gets a vendors/ folder with one party folder, made up."""
    agent, fake = world
    with session() as s:
        root = s.get(Customer, "testco").workspace_path
    from pathlib import Path

    folder = Path(root) / "vendors" / "V-501_North_Crates"
    folder.mkdir(parents=True)
    (folder / "profile.csv").write_text(f"vendor_id,name,country,contact_name,contact_email\n"
                                        f"V-501,North Crates AS,NO,Anna Lund,{CONTACT}\n")
    (Path(root) / "people" / "list.csv").write_text(f"name;mail\nAnna Lund;{CONTACT}\n")
    service._scan_cache.clear()
    try:
        from app.workspace import places as wsplaces

        wsplaces.reset()
    except ImportError:
        pytest.skip("workspace module not present")
    return agent, fake


def discovered():
    with session() as s:
        return [e.payload for e in s.scalars(select(Event).where(Event.type == "place.discovered").order_by(Event.id))]


async def test_first_mail_names_the_place_after_the_supplier(ws):
    agent, _ = ws
    await call("send_email", ctx(agent), intent="status_request", to=CONTACT, subject="Crates", body="Hello.", to_name="Anna Lund",
               party_kind="supplier", party_key="V-501")
    assert discovered() == [{"place": "supplier:v-501", "kind": "supplier", "name": "North Crates", "country": "NO"}]


async def test_unknown_supplier_falls_back_to_the_domain(ws):
    agent, _ = ws
    service.cfg.allowlist = "bob@other-vendor.test"
    await call("send_email", ctx(agent), intent="status_request", to="bob@other-vendor.test", subject="Hi", body="Hello.", to_name="Bob Smith",
               party_kind="supplier", party_key="ZZ-9")
    assert discovered()[0]["name"] == "other-vendor.test"


async def test_inbound_from_a_supplier_contact_lands_at_the_supplier(ws):
    _, fake = ws
    fake.deliver(CONTACT, "Delay notice", "We are late.", from_name="Anna Lund")
    await service.poll_once()
    [t] = service.list_threads()
    assert (t["kind"], t["party_key"], t["party"]) == ("supplier", "v-501", "supplier:v-501")
    assert discovered() == [{"place": "supplier:v-501", "kind": "supplier", "name": "North Crates", "country": "NO"}]


def test_repair_corrects_a_place_named_after_a_person(ws):
    emit("place.discovered", customer_id="testco", place="supplier:v-501", kind="supplier", name="Anna Lund")
    assert places.repair() == 1
    assert discovered()[-1] == {"place": "supplier:v-501", "kind": "supplier", "name": "North Crates", "country": "NO"}
    assert places.repair() == 0
