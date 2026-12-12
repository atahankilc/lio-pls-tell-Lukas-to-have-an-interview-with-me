"""The value scorecard (D-049): measures from the database, nothing guessed."""
from datetime import timedelta

from app.core.db import session
from app.core.models import Approval, Case, Customer, now
from app.mail.models import MailMessage, MailThread
from app.runtime import scorecard


def _by_key(r):
    return {m["key"]: m for m in r["measures"]}


def test_scorecard_measures_from_cases_and_mail(clean_db):
    t = now() - timedelta(hours=10)
    with session() as s:
        s.add(Customer(id="t", name="T", workspace_path="/nowhere"))
        s.flush()
        enforced = Case(customer_id="t", type="price_above_contract", title="a", stage="closed", status="resolved",
                        resolution="contract_price_enforced", closing_proof={"kind": "decision_and_notice",
                                                                             "notice_email_id": 1},
                        created_by="detector:price", created_at=t, closed_at=t + timedelta(hours=4),
                        deadline_at=t + timedelta(days=10))
        wrong = Case(customer_id="t", type="short_receipt", title="b", stage="closed", status="dropped",
                     resolution="invalid", created_by="detector:price", created_at=t, closed_at=t + timedelta(hours=1))
        late = Case(customer_id="t", type="late_or_unconfirmed_order", title="c", stage="awaiting", status="open",
                    created_by="lead", created_at=t, deadline_at=t - timedelta(days=1))
        s.add_all([enforced, wrong, late])
        s.flush()
        sup = MailThread(customer_id="t", counterpart_address="s@x.com", counterpart_name="Sup", kind="supplier",
                         case_id=enforced.id, subject="s", status="open")
        cust = MailThread(customer_id="t", counterpart_address="b@y.com", counterpart_name="Buyer", kind="customer",
                          subject="d", status="open")
        s.add_all([sup, cust])
        s.flush()
        s.add(Approval(case_id=enforced.id, customer_id="t", requested_by="lead", approver="B", question="q",
                       options=[], status="decided", chosen="A", mail_thread_id=cust.id,
                       created_at=t + timedelta(hours=1), decided_at=t + timedelta(hours=1, minutes=6)))
        for th, d, mins, auto in ((sup.id, "out", 5, False), (sup.id, "in", 15, False), (sup.id, "out", 30, False),
                                  (sup.id, "in", 31, True), (cust.id, "out", 60, False), (cust.id, "in", 66, False)):
            s.add(MailMessage(thread_id=th, direction=d, from_address="a", to_address="b", subject="s", text="x",
                              at=t + timedelta(minutes=mins), auto_reply=auto))
    m = _by_key(scorecard.report("t"))
    assert m["warning_lead_time"]["value"] == 10.0 and m["warning_lead_time"]["detail"]["already_overdue_when_found"] == 1
    assert m["detection_precision"]["value"] == 0.5  # one real, one wrong
    assert m["time_to_resolution"]["value"] == 4.0 and m["time_to_resolution"]["detail"]["minutes_to_decision"] == 6.0
    sr = m["supplier_responsiveness"]
    assert (sr["value"], sr["n"], sr["detail"]["median_reply_minutes"]) == (0.5, 2, 10.0)  # an auto-reply is no answer
    assert m["outcome_mix"]["detail"] == {"enforced": 1, "dropped": 1}
    assert m["buyer_effort"]["value"] == 1.0  # the decider's one reply
    assert m["disruption_avoided"]["value"] is None and m["disruption_avoided"]["needs"]
