"""The operating model (D-022, D-023): case types and exit rules, decision requests that close by mail,
autonomy by the risk of the action, the clock's wake rules. Fake mail provider, no model calls."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.db import session
from app.core.models import Approval, Case, Message, now
from app.core.tools import ToolError
from app.mail import service
from app.mail.models import MailMessage, MailThread
from app.runtime import autonomy, cases, messaging, scheduler
from app.runtime.models import MailCheck
from tests.mail.test_mail import STAFF, SUPPLIER, age_outbound, call, ctx, world  # noqa: F401  (fixture)


def in_hours(h: float) -> str:
    return (now() + timedelta(hours=h)).isoformat()


async def open_case(agent, **kw):
    args = dict(type="price_above_contract", title="Order 7 above contract", summary="Price 4.65 vs contract 4.20.",
                evidence=[{"source": "people/list.csv", "quote": "4.65"}], value_amount=450.0, value_currency="EUR",
                next_action="Ask the supplier for a corrected confirmation")
    args.update(kw)
    out = await call("open_case", ctx(agent), **args)
    return int(out.split("#")[1].split()[0])


def case(cid) -> Case:
    with session() as s:
        return s.get(Case, cid)


DECISION = dict(decider_name="Bea Buyer", decider_address=STAFF, basis="the purchasing policy routes price deviations to "
                "the category lead", topic="Order 7 price", options=[
                    {"action": "Reject the price and ask for a corrected confirmation", "effect": "saves 450 EUR",
                     "resolution": "contract_price_enforced"},
                    {"action": "Accept for this order only", "effect": "pays 450 EUR more once",
                     "resolution": "accepted_once"}],
                do_nothing_effect="the order is invoiced at 4.65", recommended="A", why_now="invoice runs Friday",
                after_reply="I write to the supplier with your decision", evidence=[
                    {"source": "people/list.csv", "quote": "4.65 confirmed vs 4.20 contract"}])


# ---------- registry and lifecycle ----------

async def test_registry_is_seeded_and_unknown_types_are_refused(world):
    agent, _ = world
    keys = {t.key for t in cases.list_types("testco")}
    assert {"price_above_contract", "contract_renewal", "late_or_unconfirmed_order"} <= keys
    with pytest.raises(ToolError, match="unknown case type"):
        await open_case(agent, type="paid_loss")
    out = await call("list_case_types", ctx(agent))
    assert "price_above_contract" in out and "Ask the supplier for" in out
    from app.core.tools import get_tool
    spec = get_tool("propose_case_type")
    await spec.fn(ctx(agent), spec.args_model(
        key="missing_certificate", name="Missing certificate", description="d",
        resolutions=[{"code": "received", "label": "Certificate received", "proof": "evidence"}],
        decider_roles=["quality"], closing_evidence="The certificate is on file."))
    cid = await open_case(agent, type="missing_certificate")
    assert case(cid).type == "missing_certificate"


async def test_open_case_is_dated_and_derives_status(world):
    agent, _ = world
    cid = await open_case(agent)
    c = case(cid)
    assert (c.stage, c.status, c.owner_agent_id) == ("evidenced", "open", agent.id)
    assert c.next_action_at <= now() and c.next_action.startswith("Ask the supplier")
    assert cases.derive_status("awaiting", "supplier", "") == "waiting_supplier"
    assert cases.derive_status("awaiting", "decision", "") == "waiting_approval"
    assert cases.derive_status("closed", "", "invalid") == "dropped"
    assert cases.derive_status("closed", "", "corrected") == "resolved"


async def test_waits_are_dated_and_short(world):
    agent, _ = world
    cid = await open_case(agent)
    with pytest.raises(ToolError, match="waiting_on"):
        await call("update_case", ctx(agent), case_id=cid, stage="awaiting", next_action_at=in_hours(1))
    out = await call("update_case", ctx(agent), case_id=cid, stage="awaiting", waiting_on="supplier", next_action_at=in_hours(9))
    assert "capped" in out and case(cid).next_action_at <= now() + cases.MAX_WAIT  # D-045: never a long sit
    await call("update_case", ctx(agent), case_id=cid, stage="awaiting", waiting_on="supplier", next_action_at=in_hours(9),
               wait_reason="the supplier promised the corrected confirmation by Tuesday")
    c = case(cid)
    # D-062: a supplier's own date is kept (their reply wakes the owner earlier)
    assert c.status == "waiting_supplier" and c.next_action_at > now() + cases.MAX_WAIT
    assert "Tuesday" in c.wait_reason
    with pytest.raises(ToolError, match="close_case"):
        await call("update_case", ctx(agent), case_id=cid, stage="closed")


async def test_only_the_owner_writes(world):
    agent, _ = world
    from app.runtime import registry
    from app.runtime.registry import AgentSpec
    other = registry.hire_agent(AgentSpec(name="O", title="t", role="r", system_prompt="x", scope={"customer": "testco"}))
    cid = await open_case(agent)
    with pytest.raises(ToolError, match="only the owner"):
        await call("update_case", ctx(other), case_id=cid, next_action="x")
    with pytest.raises(ToolError, match="only the owner"):
        await call("close_case", ctx(other), case_id=cid, resolution="invalid", summary="s",
                   evidence=[{"kind": "file", "ref": "people/list.csv"}])


async def test_close_needs_a_resolution_of_the_type_and_real_proof(world):
    agent, _ = world
    cid = await open_case(agent)
    with pytest.raises(ToolError, match="not a resolution"):
        await call("close_case", ctx(agent), case_id=cid, resolution="informed", summary="told the buyer")
    with pytest.raises(ToolError, match="recorded decision"):
        await call("close_case", ctx(agent), case_id=cid, resolution="accepted_once", summary="s")
    with pytest.raises(ToolError, match="do not resolve"):
        await call("close_case", ctx(agent), case_id=cid, resolution="corrected", summary="s",
                   evidence=[{"kind": "file", "ref": "nowhere.pdf"}])
    with pytest.raises(ToolError, match="recovered_amount"):  # D-060: money back states how much
        await call("close_case", ctx(agent), case_id=cid, resolution="corrected", summary="s",
                   evidence=[{"kind": "file", "ref": "people/list.csv", "quote": "corrected"}])
    out = await call("close_case", ctx(agent), case_id=cid, resolution="corrected", summary="Supplier corrected the price.",
                     evidence=[{"kind": "file", "ref": "people/list.csv", "quote": "corrected"}], recovered_amount=450,
                     recovered_basis="credit for the price difference")
    c = case(cid)
    assert "closed" in out and (c.stage, c.status, c.resolution, c.next_action_at) == ("closed", "resolved", "corrected", None)
    assert c.closing_proof["evidence"][0]["ref"] == "people/list.csv"
    other = await open_case(agent)
    await call("close_case", ctx(agent), case_id=other, resolution="duplicate", summary="same", duplicate_of=cid)
    assert case(other).status == "dropped"


async def test_enforced_resolution_needs_the_decision_and_our_notice(world):
    from app.evals import funnel
    from app.runtime import decisions
    agent, fake = world
    cid = await open_case(agent)
    with pytest.raises(ToolError, match="recorded choice"):
        await call("close_case", ctx(agent), case_id=cid, resolution="contract_price_enforced", summary="s")
    await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **DECISION)
    with session() as s:
        aid = s.scalars(select(Approval)).one().id
    decisions.decide_by_human(aid, "A", "hold the contract price")
    with pytest.raises(ToolError, match="notice to the supplier"):
        await call("close_case", ctx(agent), case_id=cid, resolution="contract_price_enforced", summary="s")
    age_outbound()
    await call("send_email", ctx(agent), to=SUPPLIER, subject="Order 7 price", intent="commitment", case_id=cid,
               body="As agreed in the contract, order 7 is paid at 4.20, not 4.65.", to_name="Sam Supplier",
               party_kind="supplier", party_key="S-1")
    # D-060: our notice is a claim, not money back; the case waits for the supplier
    with pytest.raises(ToolError, match="supplier's own evidence"):
        await call("close_case", ctx(agent), case_id=cid, resolution="contract_price_enforced",
                   summary="Contract price enforced; the supplier was told.")
    from app.runtime import money
    assert money.ledger([case(cid)])["claimed"] == {"EUR": 450.0}
    assert "the supplier has not answered it (1 mail(s) from us" in cases.case_card(cid)
    give_up = [{"action": "Keep the claim on file", "effect": "nothing comes back now", "resolution": "rights_reserved"},
               {"action": "Accept once", "effect": "pays 450 EUR more", "resolution": "accepted_once"}]
    with pytest.raises(ToolError, match="pursuing the money"):  # D-065: the decider can always choose to pursue
        await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **{**DECISION, "options": give_up})
    sent = fake.sent[-1]
    fake.deliver(SUPPLIER, "Re: " + sent["subject"], "Agreed. We issue a credit note of EUR 450.00 for order 7.",
                 thread_id=sent["thread_id"], from_name="Sam Supplier")
    await service.poll_once()
    with session() as s:
        reply = s.scalars(select(MailMessage).where(MailMessage.direction == "in")).one()
    card = cases.case_card(cid)  # their answer is in front of the owner, with what to do if it refuses
    assert f"latest answer (mail #{reply.id}" in card and "credit note of EUR 450.00" in card
    assert "refuses or disputes the claim" in card and "ask the decider now" in card
    await call("close_case", ctx(agent), case_id=cid, resolution="contract_price_enforced",
               summary="The supplier accepted the contract price and credits the difference.",
               evidence=[{"kind": "mail", "ref": str(reply.id), "quote": "credit note of EUR 450.00"}],
               recovered_amount=450, recovered_basis="the supplier's credit note")
    c = case(cid)
    assert c.closing_proof["kind"] == "notice_and_recovery" and c.closing_proof["notice_email_id"]
    assert c.closing_proof["recovered"] == {"amount": 450.0, "currency": "EUR", "basis": "the supplier's credit note",
                                            "stated_in_source": True}
    f = funnel.funnel("testco")
    assert f["reached"]["resolved"] == 1 and f["resolved_by"] == {"supplier": 1, "enforced": 0, "decision": 0}
    assert f["money"]["recovered"] == {"EUR": 450.0} and f["money"]["claimed"] == {}


async def test_no_decision_request_to_someone_out_of_office(world):
    agent, fake = world
    cid = await open_case(agent)
    fake.deliver(STAFF, "Automatic reply: out of office", "I am out of the office until next month.")
    await service.poll_once()
    with pytest.raises(ToolError, match="automatic reply"):
        await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **DECISION)
    for who in ("boss@customer.test", "deputy@customer.test"):  # known: they have written to us
        fake.deliver(who, "Hello", "Write to me about price decisions.")
    await service.poll_once()
    other = await open_case(agent, title="Order 9 above contract")
    await call("request_decision", ctx(agent), case_id=other, due_at=in_hours(24),
               **{**DECISION, "decider_name": "Max Boss", "decider_address": "boss@customer.test"})
    fake.deliver("boss@customer.test", "Automatic reply: out of office", "Away.", thread_id=fake.sent[-1]["thread_id"])
    await service.poll_once()
    assert "the decider is away" in messaging.unread(agent.id)[-1].body
    await call("request_decision", ctx(agent), case_id=other, due_at=in_hours(24),  # re-routed: the old one is closed
               **{**DECISION, "decider_name": "Ann Deputy", "decider_address": "deputy@customer.test"})
    with session() as s:
        assert [a.status for a in s.scalars(select(Approval).order_by(Approval.id))] == ["redirected", "pending"]
    fake.deliver(STAFF, "Back", "I am back, ask me anything.")  # a real mail after it lifts the block
    await service.poll_once()
    out = await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **DECISION)
    assert "email thread #" in out


async def test_mail_is_filed_under_the_right_case(world):
    agent, fake = world
    cid = await open_case(agent, subject={"supplier": "S-1"})
    await call("send_email", ctx(agent), to=SUPPLIER, subject="Order 7 price", body="Please confirm 4.20.",
               to_name="Sam Supplier", party_kind="supplier", party_key="S-1", case_id=cid, intent="info_request")
    other = await open_case(agent, title="Order 8 late", subject={"supplier": "S-2"})
    with session() as s:  # S-2 is a supplier we have written to before
        s.add(MailThread(customer_id="testco", counterpart_address="x@two.test", kind="supplier", party_key="s-2",
                         subject="old", status="waiting"))
    age_outbound()
    with pytest.raises(ToolError, match="is about supplier s-2"):
        await call("send_email", ctx(agent), to=SUPPLIER, subject="Quote", body="Please quote 2027 volumes.",
                   to_name="Sam Supplier", party_kind="supplier", party_key="S-1", case_id=other, intent="info_request")
    # a reply is checked against its thread's own case, whatever case the agent was working on
    with session() as s:
        thread = s.scalars(select(MailThread).where(MailThread.case_id == cid)).one()
    seen = []
    orig = autonomy.gate

    async def spy(**kw):
        seen.append(kw["case_id"])
        return await orig(**kw)
    import app.runtime.autonomy as am
    am.gate = spy
    try:
        await service.reply_email(agent_id=agent.id, thread_id=thread.id, body="Any news on the price?", case_id=other)
    except service.MailRefused:
        pass
    finally:
        am.gate = orig
    assert seen == [cid]


# ---------- decision requests ----------

async def test_decision_request_goes_out_in_the_format_and_closes_by_mail(world):
    agent, fake = world
    cid = await open_case(agent)
    out = await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **DECISION)
    assert "email thread #" in out
    sent = fake.sent[0]
    assert sent["to"] == STAFF and sent["subject"].startswith("DECISION by ") and sent["subject"].endswith("(A/B/C)")
    text = sent["text"]
    assert text.startswith("Recommend A: Reject the price") and 'Reply "A", "B" or "C".' in text
    assert "C) Do nothing: the order is invoiced at 4.65" in text and "After your reply I will:" in text
    assert "If this is not yours to decide" in text and ".." not in text and "\nWhy you: the purchasing policy" in text
    with session() as s:
        a = s.scalars(select(Approval)).one()
        t = s.get(MailThread, a.mail_thread_id)
    assert (a.status, a.recommended, t.kind, t.intent) == ("pending", "A", "customer", "decision_request")
    c = case(cid)
    assert (c.stage, c.waiting_on, c.status) == ("awaiting", "decision", "waiting_approval")
    assert c.next_action_at <= now() + timedelta(minutes=61)
    with pytest.raises(ToolError, match="already has a pending"):
        await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **DECISION)

    # the reply wakes the case owner with the options next to it
    fake.deliver(STAFF, "Re: " + sent["subject"], "A - go ahead and reject it.\nBea", thread_id=sent["thread_id"],
                 from_name="Bea Buyer")
    assert await service.poll_once() == 1
    wake = messaging.unread(agent.id)[-1]
    assert f"decision request #{a.id}" in wake.body and "record_decision" in wake.body and wake.meta["case_id"] == cid
    with session() as s:
        email = s.scalars(select(MailMessage).where(MailMessage.direction == "in")).one()
    with pytest.raises(ToolError, match="own words"):
        await call("record_decision", ctx(agent), approval_id=a.id, option="A", email_id=email.id, quote="yes do it")
    with pytest.raises(ToolError, match="option must be"):
        await call("record_decision", ctx(agent), approval_id=a.id, option="Z", email_id=email.id, quote="A - go ahead")
    out = await call("record_decision", ctx(agent), approval_id=a.id, option="a", email_id=email.id,
                     quote="A - go ahead and reject it.")
    assert "chose A" in out
    c = case(cid)
    assert (c.stage, c.waiting_on) == ("decided", "") and c.next_action.startswith("Carry out option A")
    with session() as s:
        a = s.get(Approval, a.id)
    assert (a.status, a.chosen, a.decided_by, a.decision_email_id) == ("decided", "A", STAFF, email.id)

    # now the commitment to the supplier is allowed, and the case closes by decision
    age_outbound()
    await call("send_email", ctx(agent), to=SUPPLIER, subject="Order 7 price", body="We reject 4.65; please correct to 4.20.",
               to_name="Sam Supplier", party_kind="supplier", party_key="S-1", intent="commitment", case_id=cid)
    with pytest.raises(ToolError, match="evidence"):  # D-047: a partial correction is the supplier's to show
        await call("close_case", ctx(agent), case_id=cid, resolution="partial", summary="Rejected as decided.")
    with pytest.raises(ToolError, match="supplier's own evidence"):  # D-060: and so is money coming back
        await call("close_case", ctx(agent), case_id=cid, resolution="contract_price_enforced", summary="Rejected.")


async def test_decisions_to_one_person_go_out_as_one_list(world, monkeypatch):
    from app.runtime import decisions
    monkeypatch.setenv("DECISION_BATCH_MINUTES", "30")
    agent, fake = world
    first = await open_case(agent)
    second = await open_case(agent, title="Order 8 above contract", summary="Price 5.10 vs contract 4.80.")
    out = await call("request_decision", ctx(agent), case_id=first, due_at=in_hours(48), **DECISION)
    assert "waits up to 30 minutes" in out
    await call("request_decision", ctx(agent), case_id=second, due_at=in_hours(48), **{**DECISION, "topic": "Order 8 price"})
    assert fake.sent == [] and case(first).stage == "awaiting"
    assert await decisions.flush() == []  # the window is not over
    with session() as s:
        for a in s.scalars(select(Approval)):
            a.queued_at = a.queued_at - timedelta(minutes=31)
    [thread] = await decisions.flush()
    assert len(fake.sent) == 1
    sent = fake.sent[0]
    assert sent["subject"].startswith("DECISIONS (2) by ") and "Order 7 price; Order 8 price" in sent["subject"]
    assert '"1 A, 2 A"' in sent["text"] and "\n1. Order 7 price" in sent["text"] and "\n2. Order 8 price" in sent["text"]
    assert sent["text"].count("If this is not yours") == 0 and "If one of these is not yours" in sent["text"]
    with session() as s:
        items = list(s.scalars(select(Approval).order_by(Approval.id)))
    assert [(a.mail_thread_id, a.batch_item, a.queued_at) for a in items] == [(thread, 1, None), (thread, 2, None)]

    fake.deliver(STAFF, "Re: " + sent["subject"], "1 A, 2 B\nBea", thread_id=sent["thread_id"], from_name="Bea Buyer")
    assert await service.poll_once() == 1
    wake = messaging.unread(agent.id)[-1]
    assert "list of decisions" in wake.body and f"item 2: decision request #{items[1].id}" in wake.body
    with session() as s:
        email = s.scalars(select(MailMessage).where(MailMessage.direction == "in")).one()
    await call("record_decision", ctx(agent), approval_id=items[0].id, option="A", email_id=email.id, quote="1 A")
    await call("record_decision", ctx(agent), approval_id=items[1].id, option="B", email_id=email.id, quote="2 B")
    assert (case(first).stage, case(second).stage) == ("decided", "decided")


async def test_an_urgent_decision_does_not_wait(world, monkeypatch):
    monkeypatch.setenv("DECISION_BATCH_MINUTES", "30")
    agent, fake = world
    # D-056: the due time the agent picks does not make a request urgent; the case's own need date does
    calm = await open_case(agent)
    out = await call("request_decision", ctx(agent), case_id=calm, due_at=in_hours(2), **DECISION)
    assert "waits up to 30 minutes" in out and not fake.sent
    cid = await open_case(agent)
    with session() as s:
        s.get(Case, cid).deadline_at = now() + timedelta(hours=2)
    out = await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(2), **DECISION)
    assert "sent to Bea Buyer now" in out
    assert len(fake.sent) == 1 and fake.sent[0]["subject"].startswith("DECISION")


async def test_redirect_and_a_new_request(world):
    agent, fake = world
    cid = await open_case(agent)
    await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **DECISION)
    fake.deliver(STAFF, "Re: x", "Not mine, this goes to the head of procurement.", thread_id=fake.sent[0]["thread_id"])
    await service.poll_once()
    with session() as s:
        a = s.scalars(select(Approval)).one()
        email = s.scalars(select(MailMessage).where(MailMessage.direction == "in")).one()
    await call("record_decision", ctx(agent), approval_id=a.id, option="redirect", email_id=email.id,
               quote="Not mine, this goes to the head of procurement.")
    assert case(cid).stage == "routed"
    age_outbound()
    await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **DECISION)  # a new one is allowed


async def test_the_founder_decides_from_the_ui(world):
    from fastapi.testclient import TestClient

    from app.main import app
    agent, _ = world
    cid = await open_case(agent)
    await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **DECISION)
    with TestClient(app) as c:
        r = c.post("/api/runtime/approvals/1/decide", json={"status": "approved", "answer": "go"})
        assert r.status_code == 200 and r.json()["option"] == "A"
        assert c.post("/api/runtime/approvals/1/decide", json={"option": "B"}).status_code == 400
    assert case(cid).stage == "decided"
    assert any("option A" in m.body for m in messaging.unread(agent.id))


# ---------- autonomy by the risk of the action ----------

async def test_hard_checks_by_intent(world):
    agent, fake = world
    cid = await open_case(agent)
    with pytest.raises(ToolError, match="goes to supplier"):
        await call("send_email", ctx(agent), to=STAFF, subject="s", body="b", to_name="Bea", party_kind="customer",
                   party_key="bea", intent="status_request")
    with pytest.raises(ToolError, match="request_decision"):
        await call("send_email", ctx(agent), to=STAFF, subject="s", body="b", to_name="Bea", party_kind="customer",
                   party_key="bea", intent="decision_request")
    with pytest.raises(ToolError, match="no recorded decision"):
        await call("send_email", ctx(agent), to=SUPPLIER, subject="s", body="We accept.", to_name="Sam",
                   party_kind="supplier", party_key="S-1", intent="commitment", case_id=cid)
    with pytest.raises(ToolError, match="intent must be"):
        await call("send_email", ctx(agent), to=SUPPLIER, subject="s", body="b", to_name="Sam", party_kind="supplier",
                   party_key="S-1", intent="chat")
    assert fake.sent == []
    with session() as s:
        rows = list(s.scalars(select(MailCheck)))
    assert len(rows) == 4 and all(r.verdict == "fail" and r.stage == "hard" for r in rows)


async def test_tiers_decide_whether_the_checker_runs(world, monkeypatch):
    agent, fake = world
    asked = []

    async def checker(**kw):
        asked.append(kw["intent"])
        return {"verdict": "fail" if "accept" in kw["body"] else "pass", "checks": {"one_clear_ask": True},
                "reasons": "it accepts a price", "cost_usd": 0.001, "trace_id": None}
    monkeypatch.setattr(autonomy, "check", checker)
    await call("send_email", ctx(agent), to=SUPPLIER, subject="Status", body="When will order 7 ship?", to_name="Sam",
               party_kind="supplier", party_key="S-1", intent="status_request")
    assert asked == []  # tier 0
    age_outbound()
    with pytest.raises(ToolError, match="checker stopped"):
        await call("send_email", ctx(agent), to=SUPPLIER, subject="Price", body="We accept 4.65.", to_name="Sam",
                   party_kind="supplier", party_key="S-2", intent="info_request")
    assert asked == ["info_request"] and len(fake.sent) == 1
    with session() as s:
        last = s.scalars(select(MailCheck).order_by(MailCheck.id.desc())).first()
    assert (last.stage, last.verdict, last.tier, last.checker_version) == ("checker", "fail", 1, autonomy.CHECKER_VERSION)


async def test_a_reply_in_a_decision_thread_is_checked(world, monkeypatch):
    agent, fake = world
    cid = await open_case(agent)
    await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **DECISION)
    fake.deliver(STAFF, "Re: x", "What is the contract price exactly?", thread_id=fake.sent[0]["thread_id"])
    await service.poll_once()
    asked = []

    async def checker(**kw):
        asked.append(kw["intent"])
        return {"verdict": "pass", "checks": {}, "reasons": "", "cost_usd": 0.0, "trace_id": None}
    monkeypatch.setattr(autonomy, "check", checker)
    with session() as s:
        tid = s.scalars(select(Approval)).one().mail_thread_id
    await call("reply_email", ctx(agent), thread_id=tid, body="4.20 EUR per piece, clause 4.")
    assert asked == ["reply"]  # plain replies are tier 0, but this thread carries a decision request


@pytest.mark.real_checker
async def test_checker_fails_closed(clean_db, monkeypatch):
    from app.runtime import llm

    async def broken(**kw):
        raise RuntimeError("no key")
    monkeypatch.setattr(llm, "call", broken)
    out = await autonomy.check(intent="info_request", party_kind="supplier", to_name="Sam", to_address=SUPPLIER,
                               subject="s", body="b", case_id=None, thread_text="", decision=None, agent_id=None)
    assert out["verdict"] == "fail" and "could not run" in out["reasons"]


# ---------- the clock ----------

async def test_due_cases_wake_their_owner_and_idle_turns_stall(world):
    agent, _ = world
    cid = await open_case(agent)
    messaging.mark_read([m.id for m in messaging.unread(agent.id)])
    trigger, _, duty, due = scheduler.next_wake(agent)
    assert (trigger, duty, due) == ("case", None, [cid])
    started = now()
    for i in range(cases.STALL_AFTER):
        before = scheduler._case_snapshot([cid])
        stalled = scheduler.guard_idle_cases([cid], before, started)
        assert case(cid).next_action_at > now() + timedelta(minutes=29)
        with session() as s:
            s.get(Case, cid).next_action_at = now() - timedelta(seconds=1)
    assert stalled == [cid] and case(cid).idle_wakes == cases.STALL_AFTER
    assert "(stalled)" in cases.case_card(cid)
    # a turn that moves the case resets the count
    await call("update_case", ctx(agent), case_id=cid, next_action="Write to the supplier", next_action_at=in_hours(1))
    assert case(cid).idle_wakes == 0 and scheduler.next_wake(agent) is None
    # waiting for a date the owner chose is not an idle wake, and keeps its date (D-062, D-066)
    monday = now() + timedelta(days=2)
    with session() as s:
        s.get(Case, cid).next_action_at = monday
    scheduler.guard_idle_cases([cid], scheduler._case_snapshot([cid]), now())
    assert case(cid).next_action_at == monday and case(cid).idle_wakes == 0


async def test_due_case_turn_shows_the_case_card(world, monkeypatch):
    from app.runtime import agent as agent_loop
    from app.runtime import llm
    from tests.runtime.test_agent_loop import scripted
    agent, _ = world
    cid = await open_case(agent)
    call_, seen = scripted([{"text": "Wrote to the supplier."}])
    monkeypatch.setattr(llm, "call", call_)
    res = await agent_loop.run_turn(agent.id, "case", due_case_ids=[cid])
    ctx_text = seen[0]["messages"][0]["content"]
    assert "Cases due now" in ctx_text and f"Case #{cid}" in ctx_text and "How this type ends" in ctx_text
    assert "office hours" in seen[0]["system"] and "verify authority" not in seen[0]["system"].lower()
    with session() as s:
        from app.runtime.models import Turn
        assert s.get(Turn, res.turn_id).case_id == cid


async def test_continue_later_is_capped():
    from app.core.tools import get_tool
    with pytest.raises(Exception):
        get_tool("continue_later").args_model(minutes=600, note="Monday")


async def test_outcomes_report(world):
    from app.runtime import outcomes
    agent, fake = world
    cid = await open_case(agent)
    await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **DECISION)
    r = outcomes.report("testco")
    assert r["cases"]["total"] == 1 and r["cases"]["with_external_mail"] == 1
    assert r["decision_requests"]["sent"] == 1 and r["mail"]["to_customer_staff"] == 1
    assert r["mail"]["cleared_by_intent"] == {"decision_request": 1}


def test_no_message_wakes_after_report(world):
    agent, _ = world
    messaging.mark_read([m.id for m in messaging.unread(agent.id)])
    messaging.send_message("system", agent.id, "fyi", kind="report")
    assert scheduler.next_wake(agent) is None
    with session() as s:
        assert s.scalars(select(Message).where(Message.to_id == agent.id)).first() is not None


@pytest.mark.real_checker
async def test_checker_sees_the_case_mail_of_other_threads(world, monkeypatch):
    from app.runtime import llm
    agent, fake = world
    cid = await open_case(agent)
    await call("send_email", ctx(agent), to=SUPPLIER, subject="Order 7 price", body="Please send a corrected confirmation.",
               to_name="Sam", party_kind="supplier", party_key="S-1", intent="status_request", case_id=cid)
    fake.deliver(SUPPLIER, "Re: Order 7 price", "We offer a credit note of 450 EUR instead.", thread_id=fake.sent[0]["thread_id"])
    await service.poll_once()
    seen = []

    async def fake_llm(**kw):
        from app.runtime.llm import LLMResult
        seen.append(kw["messages"][0]["content"])
        return LLMResult(text='{"checks": {}, "verdict": "pass", "reasons": ""}', tool_calls=[], stop_reason="end",
                         model="fake", input_tokens=1, output_tokens=1, cost_usd=0.0)
    monkeypatch.setattr(llm, "call", fake_llm)
    await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **DECISION)
    assert "credit note of 450 EUR" in seen[0] and "other threads" in seen[0]


async def test_a_decision_option_is_an_outcome_not_a_later_look(world):
    agent, _ = world
    cid = await open_case(agent)
    waiting = {**DECISION, "options": [{"action": "Keep collecting evidence and review again on Monday",
                                        "effect": "nothing changes yet", "resolution": "review_later"}]}
    with pytest.raises(ToolError, match="must name the resolution"):
        await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **waiting)
    await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **DECISION)
    with session() as s:
        a = s.scalars(select(Approval)).one()
    assert a.options[0]["resolution"] == "contract_price_enforced" and a.options[-1]["resolution"] == "no_action"


async def test_card_flags_a_decision_without_outcome(world):
    """D-045: a decision that only approved more waiting must not leave the case sitting."""
    agent, _ = world
    cid = await open_case(agent)
    with session() as s:
        s.add(Approval(case_id=cid, customer_id="testco", requested_by=agent.id, approver="X", decider_name="X",
                       decider_address="x@example.com", question="q", options=[{"key": "A", "action": "Keep checking"}],
                       status="decided", chosen="A"))
        s.get(Case, cid).stage = "executing"
    card = cases.case_card(cid)
    assert "names no resolution" in card and "do not ask the decider again" in card
    evidence = [r["code"] for r in cases.resolutions_of(cases.get_type(_type_of(cid), "testco"))
                if r.get("proof") in ("evidence", "either") and r not in cases.GENERIC_RESOLUTIONS]
    assert (("need no new decision" in card) == bool(evidence))  # evidence outcomes close on proof, not a new ask


def _type_of(cid):
    with session() as s:
        return s.get(Case, cid).type


async def test_do_nothing_closes_as_no_action_and_only_then(world):
    """D-048: 'Do nothing' is an outcome (no_action), not a dead end; it cannot stand in for another choice."""
    agent, _ = world
    nothing, other = await open_case(agent), await open_case(agent)
    with session() as s:
        for cid, chosen in ((nothing, "B"), (other, "A")):
            s.add(Approval(case_id=cid, customer_id="testco", requested_by=agent.id, approver="X", decider_name="X",
                           decider_address="x@example.com", question="q", status="decided", chosen=chosen,
                           options=[{"key": "A", "action": "Hold", "resolution": "contract_price_enforced"},
                                    {"key": "B", "action": "Do nothing"}]))  # an older request: no resolution on B
            s.get(Case, cid).stage = "executing"
    assert "no_action" in cases.case_card(nothing)
    await call("close_case", ctx(agent), case_id=nothing, resolution="no_action", summary="The decider chose to wait.")
    assert (case(nothing).status, case(nothing).resolution) == ("resolved", "no_action")
    with pytest.raises(ToolError, match="Do nothing"):
        await call("close_case", ctx(agent), case_id=other, resolution="no_action", summary="Nothing to do.")


async def test_a_pending_decision_waits_for_its_reply_and_says_what_it_needs(world):
    """D-050: no wake before the request is due; once due, the card says follow up, then re-route; an automatic
    reply or a reply without a choice lets a new request replace the pending one."""
    agent, _ = world
    cid = await open_case(agent)
    with session() as s:
        t = MailThread(customer_id="testco", counterpart_address=STAFF, counterpart_name="Bea", kind="customer",
                       case_id=cid, subject="d", status="open")
        s.add(t)
        s.flush()
        a = Approval(case_id=cid, customer_id="testco", requested_by=agent.id, approver="Bea", decider_name="Bea",
                     decider_address=STAFF, question="q", options=[], status="pending", mail_thread_id=t.id,
                     created_at=now() - timedelta(hours=3), due_at=now() + timedelta(hours=1))
        s.add(a)
        s.add(MailMessage(thread_id=t.id, direction="out", from_address="us", to_address=STAFF, subject="d", text="x",
                          at=now() - timedelta(hours=3)))
        s.get(Case, cid).next_action_at = now() - timedelta(minutes=1)
        tid, aid = t.id, a.id
    assert cid not in [c.id for c in cases.due_cases(agent.id)]  # not due: the reply wakes the owner
    with session() as s:
        s.get(Approval, aid).due_at = now() - timedelta(hours=2)
    assert cid in [c.id for c in cases.due_cases(agent.id)]
    assert cases.pending_hint(case_approval(aid))[0] == "overdue"
    with session() as s:
        s.add(MailMessage(thread_id=tid, direction="out", from_address="us", to_address=STAFF, subject="d", text="chase",
                          at=now() - timedelta(hours=1)))
    assert cases.pending_hint(case_approval(aid))[0] == "chased"
    with session() as s:
        s.add(MailMessage(thread_id=tid, direction="in", from_address=STAFF, to_address="us", subject="d",
                          text="Send me the volumes first.", at=now()))
    kind, text = cases.pending_hint(case_approval(aid))
    assert kind == "replied" and "record_decision" in text and "Decision request" in cases.case_card(cid)


def case_approval(aid):
    with session() as s:
        return s.get(Approval, aid)


async def test_a_refused_new_request_leaves_the_pending_one_in_place(world):
    """D-050: the old request is replaced only once the new one exists (it was lost when the new one was refused)."""
    agent, _ = world
    cid = await open_case(agent)
    with session() as s:
        t = MailThread(customer_id="testco", counterpart_address=STAFF, counterpart_name="Bea", kind="customer",
                       case_id=cid, subject="d", status="open")
        s.add(t)
        s.flush()
        a = Approval(case_id=cid, customer_id="testco", requested_by=agent.id, approver="Bea", decider_name="Bea",
                     decider_address=STAFF, question="q", options=[], status="pending", mail_thread_id=t.id,
                     created_at=now() - timedelta(hours=2), due_at=now() + timedelta(hours=1))
        s.add(a)
        s.add(MailMessage(thread_id=t.id, direction="in", from_address=STAFF, to_address="us", subject="d",
                          text="Out of office until January.", at=now() - timedelta(hours=1), auto_reply=True))
        s.flush()
        aid = a.id
    with pytest.raises(ToolError, match="automatic reply"):  # the same absent decider: refused
        await call("request_decision", ctx(agent), case_id=cid, due_at=in_hours(24), **DECISION)
    assert case_approval(aid).status == "pending"


async def test_an_unanswered_question_is_followed_up_then_asked_elsewhere(world):
    """A question to the customer's people (not a decision request) gets the same treatment: follow up once after
    CASE_QUESTION_FOLLOW_UP_MINUTES, then ask someone else; an automatic reply means ask someone else now."""
    agent, _ = world
    cid = await open_case(agent)
    with session() as s:
        t = MailThread(customer_id="testco", counterpart_address=STAFF, counterpart_name="Bea", kind="customer",
                       case_id=cid, subject="q", status="waiting", intent="question")
        s.add(t)
        s.flush()
        tid = t.id
        s.add(MailMessage(thread_id=tid, direction="out", from_address="us", to_address=STAFF, subject="q",
                          text="What is the monthly demand?", at=now() - cases.QUESTION_FOLLOW_UP / 2))
    assert "unanswered" not in cases.case_card(cid)  # not yet
    with session() as s:
        s.get(MailMessage, s.scalars(select(MailMessage.id).where(MailMessage.thread_id == tid)).one()).at = \
            now() - cases.QUESTION_FOLLOW_UP * 2
    assert "Follow up once" in cases.case_card(cid)
    with session() as s:
        s.add(MailMessage(thread_id=tid, direction="out", from_address="us", to_address=STAFF, subject="q",
                          text="Following up.", at=now() - cases.QUESTION_FOLLOW_UP * 1.5))
    assert "Ask someone else" in cases.case_card(cid)
    with session() as s:
        s.add(MailMessage(thread_id=tid, direction="in", from_address=STAFF, to_address="us", subject="q",
                          text="Out of office.", at=now(), auto_reply=True))
    assert "automatic reply" in cases.case_card(cid)
    with session() as s:
        s.get(MailThread, tid).intent = "reply"  # a notice we sent expects no answer
        s.add(MailMessage(thread_id=tid, direction="out", from_address="us", to_address=STAFF, subject="q",
                          text="FYI.", at=now() - cases.QUESTION_FOLLOW_UP * 3))
    assert "unanswered" not in cases.case_card(cid) and "Follow up once" not in cases.case_card(cid)


async def test_a_checker_change_wakes_the_owner_of_a_stopped_mail_once(world):
    from app.core import events
    from app.runtime import recheck
    agent, _ = world
    cid = await open_case(agent)
    events.emit("mail.checked", case_id=cid, verdict="fail", checker_version="old-v", reasons="route via X")
    assert recheck.wake_stopped("new-v") == [cid]
    assert recheck.wake_stopped("new-v") == []  # once per version
    events.emit("mail.checked", case_id=cid, verdict="fail", checker_version="new-v", reasons="same reason")
    assert recheck.wake_stopped("newer-v") == [cid]
    events.emit("mail.checked", case_id=cid, verdict="pass", checker_version="newer-v")
    assert recheck.wake_stopped("newest-v") == []  # the last try went through
    with session() as s:
        woke = [m for m in s.scalars(select(Message).where(Message.to_id == agent.id, Message.kind == "wake"))
                if "checker changed" in m.body]
    assert len(woke) == 2


def test_a_late_delivery_penalty_can_end_with_rights_reserved():
    types = {t["key"]: t for t in __import__("json").loads(
        (cases.SEEDS / "case_types.json").read_text())["types"]}
    codes = {r["code"]: r["proof"] for r in types["late_delivery_penalty"]["resolutions"]}
    assert codes.get("rights_reserved") == "decision"


async def test_an_open_case_carries_on_a_thread_whose_case_is_closed(world):
    """A supplier thread opened under a case later closed as a duplicate belongs to the surviving case when its
    owner names it; an open thread case is never taken over."""
    agent, _ = world
    old, new = await open_case(agent), await open_case(agent, title="Same caps, surviving case")
    assert service.thread_case(old, new) == old  # both open: the thread's own case wins
    with session() as s:
        s.get(Case, old).stage = "closed"
    assert service.thread_case(old, new) == new
    assert service.thread_case(None, new) == new and service.thread_case(old, None) == old


async def test_the_world_shows_where_a_case_is_worked_on(world):
    """An agent working on a case stands at the supplier it concerns, at the customer while it waits on their
    people, and at headquarters when the case spans several suppliers."""
    from app.core.models import Agent
    agent, _ = world
    cid = await open_case(agent)
    with session() as s:
        c = s.get(Case, cid)
        c.subject = {"supplier": "SUP-0042", "part": "X"}
    assert cases.case_place(case_get(cid)) == "supplier:sup-0042"
    with session() as s:
        s.get(Case, cid).waiting_on = "customer"
    assert cases.case_place(case_get(cid)) == "customer:testco"
    with session() as s:
        c = s.get(Case, cid)
        c.waiting_on, c.subject = "data", {"supplier_ids": ["SUP-1", "SUP-2"]}
    assert cases.case_place(case_get(cid)) == cases.HOME
    await call("get_case", ctx(agent), case_id=cid)
    with session() as s:
        assert s.get(Agent, agent.id).location == cases.HOME


def case_get(cid):
    with session() as s:
        c = s.get(Case, cid)
        s.expunge(c)
        return c


async def test_a_held_decision_mail_leaves_the_queue_without_crashing(world, monkeypatch):
    """When decision-request mail is held for review (D-054), flush gets a draft back, not a sent thread."""
    from types import SimpleNamespace

    from app.runtime import decisions
    agent, _ = world
    cid = await open_case(agent)
    with session() as s:
        a = Approval(case_id=cid, customer_id="testco", requested_by=agent.id, approver="Bea", decider_name="Bea",
                     decider_address=STAFF, question="DECISION: q\n\nPick A or B.", options=[], status="pending",
                     queued_at=now() - timedelta(hours=1), due_at=now() + timedelta(hours=1))
        s.add(a)
        s.flush()
        aid = a.id

    async def held_send(**kw):
        return SimpleNamespace(id=77)  # a MailDraft
    monkeypatch.setattr(service, "send_email", held_send)
    assert await decisions.flush() == []
    with session() as s:
        assert s.get(Approval, aid).queued_at is None and "draft #77" in s.get(Case, cid).next_action
        assert any("held for review" in m.body for m in s.scalars(select(Message).where(Message.to_id == agent.id)))
    assert await decisions.flush() == []  # nothing left to send twice


async def test_a_released_held_decision_list_links_each_request_to_the_thread(world):
    """A held numbered list of decisions, once a person sends it, carries every request it holds (by text)."""
    from app.runtime import decisions
    agent, _ = world
    cid = await open_case(agent)
    ids = []
    with session() as s:
        for k in ("Pick A or B for the price.", "Pick A or B for the date."):
            a = Approval(case_id=cid, customer_id="testco", requested_by=agent.id, approver="Bea", decider_name="Bea",
                         decider_address=STAFF, question=f"DECISION: q\n\n{k}", options=[], status="pending",
                         due_at=now() + timedelta(hours=1))
            s.add(a)
            s.flush()
            ids.append(a.id)
        other = Approval(case_id=cid, customer_id="testco", requested_by=agent.id, approver="Bea", decider_name="Bea",
                         decider_address=STAFF, question="DECISION: q\n\nSomething else.", options=[], status="pending")
        s.add(other)
        s.flush()
        oid = other.id
    with session() as s:
        items = [s.get(Approval, i) for i in ids]
    _, body = decisions.render_batch(items)
    assert sorted(decisions.link_draft_thread(None, 501, customer_id="testco", to_address=STAFF.upper(),
                                              body=body)) == ids
    with session() as s:
        assert [s.get(Approval, i).mail_thread_id for i in ids] == [501, 501]
        assert s.get(Approval, oid).mail_thread_id is None
