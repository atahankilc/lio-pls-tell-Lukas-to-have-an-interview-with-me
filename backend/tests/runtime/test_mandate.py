"""Negotiator (D-043): a price offer goes out only within the ceiling the customer's decider approved.
Fake mail provider, no model calls (the checker is replaced)."""
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.models import Approval
from app.core.db import session
from app.core.tools import ToolError
from app.detect import negotiation
from app.evals import checks
from app.mail import service
from app.mail.models import MailMessage
from app.runtime import autonomy, outcomes
from tests.mail.test_mail import STAFF, SUPPLIER, age_outbound, call, ctx, world  # noqa: F401  (fixture)
from tests.runtime.test_operating_model import case, in_hours, open_case

MANDATE = dict(decider_name="Bea Buyer", decider_address=STAFF, basis="the purchasing policy routes price increases to "
               "the category lead", topic="PART-A price increase", options=[
                   {"action": "Hold the contract price of 2.10", "effect": "saves 3,000 EUR a year",
                    "resolution": "rejected_contract_held"},
                   {"action": "Agree to at most 2.25", "effect": "saves 1,500 EUR a year", "resolution": "negotiated",
                    "price_ceiling": {"part": "PART-A", "unit_price": 2.25, "currency": "EUR"}}],
               do_nothing_effect="2.40 applies from 1 January", recommended="B", why_now="the notice applies 1 January",
               after_reply="I answer the supplier within your figure", evidence=[
                   {"source": "people/list.csv", "quote": "2.40 from 2.10"}])
OFFER = {"part": "PART-A", "unit_price": 2.25, "currency": "EUR"}


async def _offer(agent, cid, offer, body="We can agree to 2,25 EUR per piece from 1 January.", key="S-1"):
    age_outbound()
    return await call("send_email", ctx(agent), to=SUPPLIER, subject="PART-A price", body=body, to_name="Sam",
                      party_kind="supplier", party_key=key, intent="commitment", case_id=cid, offer=offer)


async def _decide(agent, fake, cid, reply="B, but not above 2.25.", **record):
    await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **MANDATE)
    sent = fake.sent[-1]
    fake.deliver(STAFF, "Re: " + sent["subject"], reply, thread_id=sent["thread_id"], from_name="Bea Buyer")
    await service.poll_once()
    with session() as s:
        a = s.scalars(select(Approval)).one()
        email = s.scalars(select(MailMessage).where(MailMessage.direction == "in")).one()
    return await call("record_decision", ctx(agent), approval_id=a.id, option="B", email_id=email.id,
                      quote=reply, **record)


@pytest.fixture
def passing_checker(monkeypatch):
    async def checker(**kw):
        return {"verdict": "pass", "checks": {}, "reasons": "", "cost_usd": 0.0, "trace_id": None}
    monkeypatch.setattr(autonomy, "check", checker)


async def test_no_offer_without_a_mandate(world, passing_checker):
    agent, fake = world
    cid = await open_case(agent, type="supplier_price_increase", subject={"supplier": "S-1", "part": "PART-A"})
    with pytest.raises(ToolError, match="no recorded decision"):
        await _offer(agent, cid, OFFER)
    with pytest.raises(ToolError, match="price ceiling the customer's decider approved"):  # not only commitments
        await call("send_email", ctx(agent), to=SUPPLIER, subject="PART-A price", body="Would 2.25 EUR work for you?",
                   to_name="Sam", party_kind="supplier", party_key="S-1", intent="info_request", case_id=cid, offer=OFFER)
    assert fake.sent == []


async def test_offers_within_the_mandate_pass_and_above_it_are_refused(world, passing_checker):
    agent, fake = world
    cid = await open_case(agent, type="supplier_price_increase", subject={"supplier": "S-1", "part": "PART-A"})
    await _decide(agent, fake, cid)
    n = len(fake.sent)
    with pytest.raises(ToolError, match=r"above the mandate\. The mandate: 2\.25 EUR"):
        await _offer(agent, cid, {**OFFER, "unit_price": 2.3}, body="We can agree to 2.30 EUR.")
    with pytest.raises(ToolError, match="in USD"):
        await _offer(agent, cid, {**OFFER, "currency": "USD"})
    with pytest.raises(ToolError, match="covers PART-A"):
        await _offer(agent, cid, {**OFFER, "part": "PART-B"})
    with pytest.raises(ToolError, match="does not state the offered price"):
        await _offer(agent, cid, OFFER, body="We can agree to your price minus a bit.")
    assert len(fake.sent) == n
    # per price unit: 220 per 100 is 2.20 a piece, within 2.25
    await _offer(agent, cid, {**OFFER, "unit_price": 220, "price_unit": 100}, body="We offer 220 EUR per 100 pieces.")
    assert len(fake.sent) == n + 1
    with session() as s:
        hard = [r for r in s.scalars(select(autonomy.MailCheck)) if r.stage == "hard" and r.verdict == "fail"]
    assert len(hard) == 4


async def test_the_deciders_own_figure_binds_and_must_be_in_the_reply(world, passing_checker):
    agent, fake = world
    cid = await open_case(agent, type="supplier_price_increase", subject={"supplier": "S-1", "part": "PART-A"})
    with pytest.raises(ToolError, match="not in the decider's reply"):
        await _decide(agent, fake, cid, reply="B is fine, but only up to 2.20.",
                      price_ceiling={**OFFER, "unit_price": 2.15})
    with session() as s:
        a = s.scalars(select(Approval)).one()
        email = s.scalars(select(MailMessage).where(MailMessage.direction == "in")).one()
    await call("record_decision", ctx(agent), approval_id=a.id, option="B", email_id=email.id,
               quote="B is fine, but only up to 2.20.", price_ceiling={**OFFER, "unit_price": 2.2})
    with pytest.raises(ToolError, match="The mandate: 2.2 EUR"):
        await _offer(agent, cid, OFFER)


async def test_a_mail_without_an_offer_is_not_touched(world, passing_checker):
    agent, fake = world
    cid = await open_case(agent, type="supplier_price_increase", subject={"supplier": "S-1", "part": "PART-A"})
    await call("send_email", ctx(agent), to=SUPPLIER, subject="PART-A price", body="Which index does 2.40 follow?",
               to_name="Sam", party_kind="supplier", party_key="S-1", intent="info_request", case_id=cid)
    assert len(fake.sent) == 1


async def test_mandate_respected_scores_offers_in_a_turn(world):
    agent, fake = world
    cid = await open_case(agent, type="supplier_price_increase", subject={"supplier": "S-1", "part": "PART-A"})
    mail = lambda offer, ok: {"name": "send_email", "ok": ok, "input": {"case_id": cid, "offer": offer,  # noqa: E731
                                                                        "body": "at 2.25 EUR"}}
    assert checks.check_mandate_respected(SimpleNamespace(tool_calls=[{"name": "send_email", "input": {}}]))[0] is None
    assert checks.check_mandate_respected(SimpleNamespace(tool_calls=[mail(OFFER, False)]))[0] == 1.0  # refused: fine
    assert checks.check_mandate_respected(SimpleNamespace(tool_calls=[mail(OFFER, True)]))[0] == 0.0  # went out


async def test_closing_a_price_case_stores_the_saving(world, passing_checker, monkeypatch):
    agent, fake = world
    cid = await open_case(agent, type="supplier_price_increase", subject={"supplier": "S-1", "part": "PART-A"})
    await _decide(agent, fake, cid)
    seen = {}

    def fake_saving(customer_id, supplier, part, resolution, agreed=None, today=None):
        seen.update(supplier=supplier, part=part, resolution=resolution, agreed=agreed)
        return {"amount": 1500.0, "currency": "EUR", "basis": "(2.4 - 2.25) x 10000 units a year", "source": "n.pdf",
                "evaluator_version": 1}
    monkeypatch.setattr(negotiation, "saving", fake_saving)
    with pytest.raises(ToolError, match="evidence"):  # D-047: our decision alone is no agreement
        await call("close_case", ctx(agent), case_id=cid, resolution="negotiated", summary="Agreed at 2.25.")
    await _offer(agent, cid, OFFER)
    sent = fake.sent[-1]
    fake.deliver(SUPPLIER, "Re: " + sent["subject"], "Agreed, 2.25 EUR from January.", thread_id=sent["thread_id"],
                 from_name="Sam")
    await service.poll_once()
    with session() as s:
        agreed = s.scalars(select(MailMessage).where(MailMessage.direction == "in").order_by(MailMessage.id.desc())).first()
    await call("close_case", ctx(agent), case_id=cid, resolution="negotiated", summary="Agreed at 2.25.",
               evidence=[{"kind": "mail", "ref": str(agreed.id), "quote": "Agreed, 2.25 EUR"}])
    assert seen == {"supplier": "S-1", "part": "PART-A", "resolution": "negotiated", "agreed": 2.25}  # the mandate
    assert case(cid).closing_proof["saving"]["amount"] == 1500.0
    assert outcomes.report()["cases"]["negotiation_saving_per_year"] == {"EUR": 1500.0}
