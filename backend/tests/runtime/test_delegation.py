"""D-056: what a decider says about being asked is learned from their reply, in their own words."""
import json
from datetime import timedelta
from types import SimpleNamespace

from app.core.db import session
from app.core.models import Approval, Case, Customer, now
from app.knowledge import store
from app.mail.models import MailMessage, MailThread
from app.runtime import delegation, llm

REPLY = ("hi ilka. 1 a. pursue the no-cost splits, keep the requested dates. any spend or date change comes back to me. "
         "running into cfo jour fixe m.")


def _setup():
    with session() as s:
        s.add(Customer(id="t", name="T", workspace_path="/nowhere"))
        s.flush()
        c = Case(customer_id="t", type="late_or_unconfirmed_order", title="x", stage="decided", status="open")
        s.add(c)
        s.flush()
        th = MailThread(customer_id="t", counterpart_address="boss@cust.example", counterpart_name="Boss",
                        kind="customer", case_id=c.id, subject="d", status="open")
        s.add(th)
        s.flush()
        m = MailMessage(thread_id=th.id, direction="in", from_address="boss@cust.example", to_address="us",
                        subject="Re: d", text=REPLY, at=now())
        s.add(m)
        s.flush()
        a = Approval(case_id=c.id, customer_id="t", requested_by="lead", approver="Boss", decider_name="Boss",
                     decider_address="boss@cust.example", question="q", options=[], status="decided", chosen="A",
                     decision_email_id=m.id, mail_thread_id=th.id, created_at=now() - timedelta(minutes=8),
                     decided_at=now(), due_at=now() + timedelta(hours=1))
        s.add(a)
        s.add(Approval(case_id=c.id, customer_id="t", requested_by="lead", approver="Boss", decider_name="Boss",
                       decider_address="boss@cust.example", question="q2", options=[], status="pending",
                       created_at=now() - timedelta(hours=3), due_at=now() - timedelta(hours=1)))
        s.flush()
        return a.id, m.id


async def test_standing_instructions_are_kept_only_with_their_words(clean_db, monkeypatch):
    aid, mid = _setup()
    out = {"instructions": [
        {"rule": "No-cost requests for split delivery may be pursued without asking; spend or a date change comes back.",
         "quote": "pursue the no-cost splits, keep the requested dates. any spend or date change comes back to me"},
        {"rule": "Every claim above 10k needs the CFO.", "quote": "claims above 10k go to the cfo"},  # not in the mail
    ]}

    async def fake_call(**kw):
        return SimpleNamespace(text=json.dumps(out), trace_id=None, cost_usd=0.0)
    monkeypatch.setattr(llm, "call", fake_call)
    stored = await delegation.learn_from_reply(aid)
    assert len(stored) == 1 and stored[0]["rule"].startswith("No-cost requests")
    claims = delegation.known("t", "Boss@Cust.example")
    assert len(claims) == 1 and claims[0].source == f"email:{mid}" and claims[0].trust == "customer_staff"
    assert await delegation.learn_from_reply(aid) == []  # the same words again: nothing new

    text = delegation.describe("t", "boss@cust.example")
    assert "1 of our requests waiting on them (1 overdue)" in text and "median answer 8.0 min" in text
    assert "pursue the no-cost splits" in text and f"email:{mid}" in text
    assert store.active_claims("t", "person", "boss@cust.example")[0].kind == "guidance"
