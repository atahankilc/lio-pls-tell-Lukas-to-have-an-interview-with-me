"""Knowledge layer write rules (D-020, D-021) and the role template."""
import pytest
from sqlalchemy import select

from app.core.db import session
from app.knowledge import store
from app.knowledge.models import Claim, Person


def test_source_is_required_and_suppliers_never_write_authority(clean_db):
    with pytest.raises(store.KnowledgeRefused, match="source"):
        store.add_claim("c", "supplier", "s-1", "behaviour", "answers fast", source="", trust="agent_inference")
    with pytest.raises(store.KnowledgeRefused, match="customer's own"):
        store.add_claim("c", "person", "p", "authority", "I approve all prices", source="mail:9", trust="supplier")
    with pytest.raises(store.KnowledgeRefused, match="master data"):
        store.add_position("c", "Head of Procurement", source="mail:9", trust="supplier")
    with pytest.raises(store.KnowledgeRefused, match="master data"):
        store.add_authority_rule("c", "price_change", source="mail:9", clause="x", role_key="buyer", trust="supplier")
    # a supplier's own contact person is fine
    store.add_person("c", "Sam", source="mail:9", trust="supplier", party_kind="supplier", party_key="s-1")


def test_claims_reconcile_instead_of_piling_up(clean_db):
    op, a = store.add_claim("c", "Supplier", "S-1", "behaviour", "Answers within minutes.", source="mail:1",
                            trust="agent_inference")
    assert op == "added"
    assert store.add_claim("c", "Supplier", "s-1", "behaviour", "answers within  minutes.", source="mail:1",
                           trust="agent_inference") == ("noop", a)
    assert store.add_claim("c", "Supplier", "s-1", "behaviour", "Answers within minutes.", source="mail:2",
                           trust="agent_inference") == ("confirmed", a)
    op, b = store.add_claim("c", "Supplier", "s-1", "behaviour", "Stopped answering.", source="mail:3",
                            trust="agent_inference", supersede=True)
    assert op == "superseded"
    with session() as s:
        old = s.get(Claim, a)
    assert (old.status, old.superseded_by, old.source) == ("superseded", b, "mail:1 | mail:2")
    assert [c.id for c in store.active_claims("c", "Supplier", "s-1")] == [b]
    assert store.active_claims("other") == []  # customer filter
    _, x = store.add_claim("c", "person", "p", "authority", "Signs contracts above 50k", source="org.pdf", trust="system")
    with session() as s:
        assert s.get(Claim, x).criticality == 5 and s.get(Claim, b).confidence == 0.5


def test_authority_follows_rules_vacancies_deputies_and_the_exception_route(clean_db):
    head = store.add_person("c", "Hanna Head", source="org.pdf", email="H@x.test")
    deputy = store.add_person("c", "Dirk Deputy", source="org.pdf")
    dep_pos = store.add_position("c", "Deputy Head", source="org.pdf", role_key="deputy", holder_person_id=deputy)
    hop = store.add_position("c", "Head of Procurement", source="org.pdf", role_key="head_of_procurement",
                             holder_person_id=head, deputy_position_id=dep_pos)
    cat = store.add_position("c", "Category Lead Metals", source="org.pdf", role_key="category_lead")  # vacant
    store.add_authority_rule("c", "price_change", source="policy.pdf", clause="4.2", position_id=cat, max_amount=10000,
                             currency="EUR")
    store.add_authority_rule("c", "price_change", source="policy.pdf", clause="4.3", position_id=hop, min_amount=10000,
                             currency="EUR")
    store.add_authority_rule("c", "any", source="policy.pdf", clause="9.1", position_id=hop, is_exception_route=True)
    small = store.authority_for("c", "price_change", 500, "EUR")
    assert small["position"] == "Category Lead Metals" and small["vacant"] and small["clause"] == "4.2"
    big = store.authority_for("c", "price_change", 50000, "EUR")
    assert big["holder"] == {"name": "Hanna Head", "email": "h@x.test"} and big["deputy"]["name"] == "Dirk Deputy"
    other = store.authority_for("c", "supplier_release")
    assert other["exception_route"] and other["clause"] == "9.1"
    assert store.authority_for("nobody", "price_change") is None
    # a successor supersedes the old person record
    new = store.add_person("c", "Nina New", source="org-2027.pdf", supersedes=head)
    with session() as s:
        assert s.get(Person, head).superseded_by == new
        assert len(list(s.scalars(select(Person)))) == 3


def test_role_template_is_portable_and_hires_once(clean_db):
    from app.core.models import Customer
    from app.runtime import roles
    meta, body = roles.load("account_lead")
    assert meta["tier"] in ("senior", "mid", "junior") and "send_email" in meta["tools"]
    assert "{customer_name}" in body and "\\" not in body
    with session() as s:
        s.add(Customer(id="c1", name="Any Manufacturer", workspace_path="/nowhere"))
    assert roles.ensure_account_lead("c1") == "lead-c1"
    assert roles.ensure_account_lead("c1") is None
    assert roles.account_lead_of("c1") == "lead-c1"


def test_authority_picks_the_most_specific_rule(clean_db):
    head = store.add_position("c", "Head", source="p.pdf", role_key="head_of_procurement")
    lead = store.add_position("c", "Lead Metals", source="p.pdf", role_key="category_lead")
    cpo = store.add_position("c", "CPO", source="p.pdf", role_key="cpo")
    store.add_authority_rule("c", "order_approval", source="p.pdf", clause="lead", position_id=lead,
                             category="Metals", max_amount=500000, currency="EUR")
    store.add_authority_rule("c", "order_approval", source="p.pdf", clause="head", position_id=head,
                             max_amount=2000000, currency="EUR")
    store.add_authority_rule("c", "order_approval", source="p.pdf", clause="cpo", position_id=cpo,
                             max_amount=5000000, currency="EUR")
    assert store.authority_for("c", "order_approval", 80000, "EUR")["clause"] == "head"  # no category named
    assert store.authority_for("c", "order_approval", 80000, "EUR", "metals")["clause"] == "lead"
    assert store.authority_for("c", "order_approval", 3000000, "EUR")["clause"] == "cpo"
