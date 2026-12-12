"""D-064: the company learns from people's words in any mail, and from experience with each counterpart."""
import json
from datetime import timedelta
from types import SimpleNamespace

from app.core.db import session
from app.core.models import Customer, now
from app.knowledge import store
from app.mail.models import MailMessage, MailThread
from app.runtime import delegation, learning, llm

NOTE = "received. nils owns the route and the sap check, so please not another email trail to me on this."
SUP = ["We will check with finance and revert after the internal reconciliation.",
       "Our finance team must complete the internal reconciliation before we can issue any credit note.",
       "As written before, documents follow the internal reconciliation, expected on Monday."]


def _world():
    with session() as s:
        s.add(Customer(id="t", name="T", workspace_path="/nowhere"))
        boss = MailThread(customer_id="t", counterpart_address="boss@cust.example", counterpart_name="Boss",
                          kind="customer", subject="hold", status="open")
        sup = MailThread(customer_id="t", counterpart_address="sales@sup.example", counterpart_name="Chen",
                         kind="supplier", party_key="sup-1", subject="price", status="open")
        s.add_all([boss, sup])
        s.flush()
        t0 = now() - timedelta(hours=3)
        note = MailMessage(thread_id=boss.id, direction="in", from_address="boss@cust.example", to_address="us",
                           subject="Re: hold", text=NOTE, at=t0)
        s.add(note)
        ids = []
        for i, text in enumerate(SUP):
            s.add(MailMessage(thread_id=sup.id, direction="out", from_address="us", to_address="sales@sup.example",
                              subject="price", text="please confirm", at=t0 + timedelta(minutes=30 * i)))
            m = MailMessage(thread_id=sup.id, direction="in", from_address="sales@sup.example", to_address="us",
                            subject="Re: price", text=text, at=t0 + timedelta(minutes=30 * i + 5))
            s.add(m)
            s.flush()
            ids.append(m.id)
        s.flush()
        return note.id, ids


async def test_any_customer_mail_is_read_for_instructions_once(clean_db, monkeypatch):
    note_id, _ = _world()
    out = {"instructions": [{"rule": "Nils owns the route and SAP check; do not send Boss more mail on it.",
                             "quote": "nils owns the route and the sap check, so please not another email trail"}]}

    async def fake(**kw):
        return SimpleNamespace(text=json.dumps(out), trace_id=None, cost_usd=0.0)
    monkeypatch.setattr(llm, "call", fake)

    async def no_merge(*a, **k):
        return None
    monkeypatch.setattr(delegation, "consolidate", no_merge)
    assert learning.unread_customer_mails(10) == [note_id]  # supplier mails are not instructions
    assert await learning.read_people() == 1
    assert learning.unread_customer_mails(10) == []  # read once
    rules = delegation.known("t", "boss@cust.example")
    assert len(rules) == 1 and "Nils owns" in rules[0].statement and rules[0].trust == "customer_staff"


async def test_experience_becomes_patterns_backed_by_their_words(clean_db, monkeypatch):
    _, ids = _world()
    seen = {}

    async def fake(**kw):
        seen["material"] = kw["messages"][0]["content"]
        return SimpleNamespace(text=json.dumps({"patterns": [
            {"pattern": "They send no document or credit before their internal reconciliation.",
             "quotes": [{"email_id": ids[1], "quote": "must complete the internal reconciliation before we can issue"}]},
            {"pattern": "They always agree at once.", "quotes": [{"email_id": ids[0], "quote": "we agree"}]},  # not said
        ]}), trace_id=None, cost_usd=0.0)
    monkeypatch.setattr(llm, "call", fake)
    due = learning.counterparts()
    assert [(c["subject_kind"], c["subject_key"]) for c in due] == [("supplier", "sup-1")]  # boss: one mail only
    stored = await learning.digest(due[0])
    assert len(stored) == 1 and "Median minutes from our mail to their answer: 5" in seen["material"]
    claims = [c for c in store.active_claims("t", "supplier", "sup-1") if c.kind == "behaviour"]
    assert len(claims) == 1 and claims[0].trust == "agent_inference" and f"mail #{ids[1]}" in claims[0].statement
    assert learning.counterparts() == []  # nothing new since the digest
