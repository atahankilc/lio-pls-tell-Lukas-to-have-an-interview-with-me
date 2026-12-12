"""Step 2 of the foundations (D-029): ingestion, record checks, doc_<type> tables, the company model,
who_decides, trust from the source, automatic replies, the layered briefing."""
import json
from datetime import UTC, datetime

from sqlalchemy import select

from app.core.db import session
from app.core.tools import get_tool
from app.knowledge import briefing, company_model, ingest, store, tools
from app.knowledge.models import Claim, Document, DocRecord
from app.workspace import files, tables
from tests.workspace.conftest import fake_llm, make_text_pdf, ws  # noqa: F401  (fixtures)

CONFIRMATION = ("ORDER CONFIRMATION 77001\nLine 10  Part AX-1  1,000 pcs  unit price 4.65 EUR\n"
                "Delivery 2026-12-20 FCA\n* Prices subject to surcharge from January.")
ORG = ("Organisation\nHead of Purchasing: Rita Roe (rita@buyer.test)\nCategory Lead Metals: vacant since 1 Nov\n"
       "Deputy of the Category Lead Metals: Head of Purchasing\nApproval: orders above 50,000 EUR need the Head of "
       "Purchasing. Anything not covered goes to the Head of Purchasing.")


def _index_answer(kw) -> str:
    user = kw["messages"][0]["content"]
    if kw.get("name") == "ingest-document" and "77001" in user:
        return json.dumps({
            "doc_type": "order_confirmation", "title": "Confirmation 77001",
            "summary_en": "Supplier confirms order 77001 at 4.65 EUR with a surcharge footnote.",
            "identifiers": {k: [] for k in ingest.IDENTIFIER_KINDS} | {"orders": ["77001"]},
            "records": [
                {"page": 1, "quote": "Line 10  Part AX-1  1,000 pcs  unit price 4.65 EUR",
                 "fields": [{"name": "order_number", "value": "77001"}, {"name": "part_number", "value": "AX-1"},
                            {"name": "unit_price", "value": "4.65"}, {"name": "currency", "value": "EUR"}]},
                {"page": 1, "quote": "unit price 4.20 EUR as agreed",  # not in the document: must not count
                 "fields": [{"name": "order_number", "value": "77001"}, {"name": "unit_price", "value": "4.20"}]},
            ]})
    if kw.get("name") == "ingest-document":
        return json.dumps({"doc_type": "org_chart", "title": "Organisation", "summary_en": "Org chart and approvals.",
                           "identifiers": {k: [] for k in ingest.IDENTIFIER_KINDS}, "records": []})
    if kw.get("name") == "extract-company-model":
        return json.dumps({
            "persons": [{"name": "Rita Roe", "email": "rita@buyer.test", "phone": "", "org_unit": "Purchasing",
                         "source": "org.pdf"}],
            "positions": [
                {"title": "Head of Purchasing", "role_key": "head_of_procurement", "holder": "Rita Roe",
                 "deputy_title": "", "reports_to_title": "", "valid_from": "", "source": "org.pdf"},
                {"title": "Category Lead Metals", "role_key": "category_lead", "holder": "",
                 "deputy_title": "Head of Purchasing", "reports_to_title": "Head of Purchasing", "valid_from": "",
                 "source": "org.pdf"}],
            "authority_rules": [
                {"action_type": "order_approval", "category": "", "min_amount": "50,000", "max_amount": "",
                 "currency": "EUR", "position_title": "Head of Purchasing", "joint_with_title": "",
                 "is_exception_route": False, "clause": "orders above 50,000 EUR", "source": "org.pdf"},
                {"action_type": "price_change", "category": "metals", "min_amount": "", "max_amount": "",
                 "currency": "", "position_title": "Category Lead Metals", "joint_with_title": "",
                 "is_exception_route": False, "clause": "metal prices", "source": "org.pdf"},
                {"action_type": "exception", "category": "", "min_amount": "", "max_amount": "", "currency": "",
                 "position_title": "Head of Purchasing", "joint_with_title": "", "is_exception_route": True,
                 "clause": "Anything not covered", "source": "org.pdf"}]})
    return "{}"


async def test_ingest_checks_quotes_builds_tables_and_company_model(ws, fake_llm):  # noqa: F811
    customer, root, ctx = ws
    make_text_pdf(root / "conf.pdf", [CONFIRMATION])
    make_text_pdf(root / "org.pdf", [ORG])
    (root / "orders.csv").write_text("order,part,price\n77001,AX-1,4.20\n")
    files.scan(customer)
    fake_llm.text = _index_answer

    r = await ingest.ingest_customer("testco")
    assert (r["indexed"], r["failed"], r["left"]) == (3, 0, 0)
    assert r["company_model"]["authority_rules"] == 3

    with session() as s:
        recs = list(s.scalars(select(DocRecord).order_by(DocRecord.id)))
        table_doc = s.scalars(select(Document).where(Document.path == "orders.csv")).one()
    assert [x.quote_verified for x in recs] == [True, False]  # the invented quote is kept but marked
    assert table_doc.via == "table" and not [c for c in fake_llm.calls if "orders.csv" in str(c.get("metadata"))]

    # only verified records reach SQL, and they join with the customer's own tables
    tables.load(customer, "orders.csv")
    q = tables.query(customer, "SELECT c.unit_price, o.price FROM doc_order_confirmation c "
                               "JOIN orders o ON o.order = c.order_number")
    assert q.rows == [("4.65", 4.2)]

    # nothing new: no second model call
    n = len(fake_llm.calls)
    assert (await ingest.ingest_customer("testco"))["indexed"] == 0 and len(fake_llm.calls) == n

    # who decides: by amount, vacancy with deputy, and the exception route
    out = await get_tool("who_decides").fn(ctx, get_tool("who_decides").args_model(
        action_type="order_approval", amount=80000, currency="EUR"))
    assert "Rita Roe" in out and "orders above 50,000 EUR" in out
    out = await get_tool("who_decides").fn(ctx, get_tool("who_decides").args_model(
        action_type="price_change", category="metals"))
    assert "VACANT" in out and "Deputy: Head of Purchasing: Rita Roe" in out
    out = await get_tool("who_decides").fn(ctx, get_tool("who_decides").args_model(action_type="claim"))
    assert "exception route" in out

    # search and the card
    hits = tools.search("testco", "surcharge")
    assert hits and hits[0]["path"] == "conf.pdf"
    card, _ = briefing.customer_card("testco")
    assert "Category Lead Metals" in card and "VACANT" in card and "3 documents indexed" in card
    cov = tools.coverage("testco")
    assert cov["by_type"]["order_confirmation"]["unverified"] == 1 and cov["company_model"]["vacancies"] == 1


async def test_company_model_rerun_replaces_its_rows(ws, fake_llm):  # noqa: F811
    customer, root, _ = ws
    make_text_pdf(root / "org.pdf", [ORG])
    files.scan(customer)
    fake_llm.text = _index_answer
    await ingest.ingest_customer("testco")
    await company_model.extract("testco")
    r = store.authority_for("testco", "order_approval", 90000, "EUR")
    assert r["holder"]["name"] == "Rita Roe"
    assert company_model.describe("testco").count("Head of Purchasing [") == 1


async def test_note_sets_trust_from_the_source(ws):  # noqa: F811
    from app.mail.models import MailMessage, MailThread
    _, _, ctx = ws
    with session() as s:
        t = MailThread(customer_id="testco", counterpart_address="sam@supplier.test", kind="supplier", party_key="S-1",
                       subject="x", status="replied")
        s.add(t)
        s.flush()
        m = MailMessage(thread_id=t.id, direction="in", from_address="sam@supplier.test", to_address="us@x.test",
                        subject="x", text="We ship Friday.", at=datetime.now(UTC))
        s.add(m)
        s.flush()
        mid = m.id
    note = get_tool("note")

    async def write(source, kind="availability"):
        return await note.fn(ctx, note.args_model(subject_kind="supplier", subject_key="S-1", kind=kind,
                                                  statement=f"fact from {source}", source=source))
    assert "trust supplier" in await write(f"email:{mid}")
    assert "trust system" in await write("file:contracts/s1.pdf")
    assert "trust agent_inference" in await write("case:3")
    try:
        await write("file:x.pdf", kind="authority")
        raise AssertionError("authority must be refused")
    except Exception as e:
        assert "company model" in str(e)


def test_auto_reply_is_an_availability_claim_and_not_an_answer(clean_db):
    from app.core.models import Customer
    from app.mail import service
    from app.mail.models import MailThread
    from app.mail.provider import InboundMessage
    with session() as s:
        s.add(Customer(id="testco", name="Test Co", workspace_path="/nowhere"))
        t = MailThread(customer_id="testco", counterpart_address="sam@supplier.test", kind="supplier",
                       party_key="S-1", subject="Order 1", status="sent", provider_thread_id="th-1")
        s.add(t)
        s.flush()
        tid = t.id
    msg = InboundMessage(message_id="m-1", thread_id="th-1", from_address="sam@supplier.test", from_name="Sam",
                         to_address="us@x.test", subject="Abwesenheitsnotiz: Order 1",
                         text="Ich bin bis 18.12.2026 nicht im Büro.", at=datetime.now(UTC))
    m = service.ingest(msg)
    assert m.auto_reply
    with session() as s:
        assert s.get(MailThread, tid).status == "sent"
        c = s.scalars(select(Claim)).one()
    assert (c.kind, c.subject_key, c.trust) == ("availability", "sam@supplier.test", "supplier")
    assert "18.12.2026" in c.statement


def test_task_context_shows_claims_about_the_case_entities(clean_db):
    from app.core.models import Case
    with session() as s:
        c = Case(customer_id="testco", type="short_receipt", title="t", summary="s", subject={"supplier": "S-9"},
                 evidence=[], owner_agent_id="a")
        s.add(c)
        s.flush()
        cid = c.id
    store.add_claim("testco", "supplier", "S-9", "behaviour", "Confirms by phone only.", source="case:1",
                    trust="agent_inference")
    store.add_claim("testco", "supplier", "S-8", "behaviour", "Unrelated.", source="case:1", trust="agent_inference")
    text, claim_ids, _ = briefing.task_context("testco", [cid])
    assert "Confirms by phone only." in text and "Unrelated." not in text and len(claim_ids) == 1


async def test_ingested_files_count_as_read_in_workspace_coverage(ws, fake_llm):  # noqa: F811
    from app.workspace import coverage
    customer, root, _ = ws
    make_text_pdf(root / "conf.pdf", [CONFIRMATION])
    (root / "orders.csv").write_text("order,part,price\n77001,AX-1,4.20\n")
    files.scan(customer)
    assert coverage.coverage(customer)["totals"]["understood"] == 0
    fake_llm.text = _index_answer
    await ingest.ingest_customer("testco")
    cov = coverage.coverage(customer)
    assert cov["totals"]["understood"] == 1.0 and cov["knowledge"]["indexed"] == 2
