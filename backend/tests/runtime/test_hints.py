"""Hand-steered cases are told apart from the agents' own work (D-063)."""
from datetime import timedelta

from app.core import events
from app.core.db import session
from app.core.models import Case, Customer, now
from app.evals import funnel
from app.runtime import hints


def test_closes_after_a_hint_are_counted_apart(clean_db):
    with session() as s:
        s.add(Customer(id="t", name="T", workspace_path="/nowhere"))
        t = now()
        alone = Case(customer_id="t", type="x", title="a", stage="closed", status="resolved", resolution="claimed",
                     closed_at=t)
        early = Case(customer_id="t", type="x", title="b", stage="closed", status="resolved", resolution="claimed",
                     closed_at=t - timedelta(hours=1))
        steered = Case(customer_id="t", type="x", title="c", stage="closed", status="resolved",
                       resolution="rights_reserved", closed_at=t + timedelta(minutes=5))
        still = Case(customer_id="t", type="x", title="d", stage="awaiting", status="waiting_supplier",
                     waiting_on="supplier")
        s.add_all([alone, early, steered, still])
        s.flush()
        ids = early.id, steered.id, still.id
    for cid in ids:
        events.emit("case.hinted", customer_id="t", case_id=cid, text="do this")
    assert hints.hinted([*ids, 999]) == sorted(ids)
    with session() as s:
        cs = list(s.query(Case))
    out = funnel.steered(cs)
    # "early" closed before its hint: the agents' own
    assert (out["closed_alone"], out["closed_after_hint"], out["open_hinted"]) == (2, 1, 1)
