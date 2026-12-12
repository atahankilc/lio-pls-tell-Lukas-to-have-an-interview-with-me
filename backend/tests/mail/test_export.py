"""The interview export: verbatim words, no addresses, no portal specifics. Made-up data, other layout."""
from datetime import UTC, datetime

import openpyxl
import pytest

from app.core.db import session
from app.core.models import Customer
from app.mail import export
from app.mail.models import MailMessage, MailThread
from app.runtime import registry
from app.runtime.registry import AgentSpec


@pytest.fixture
def shop(clean_db, tmp_path):
    ws = tmp_path / "files"
    (ws / "partners").mkdir(parents=True)
    (ws / "partners" / "vendors.csv").write_text(
        "vendor_id;name;legal_name;category;country;contact_name;contact_email\n"
        "V-77;Fjord Fasteners;Fjord Fasteners AS;Bolts;NO;Ingrid Berg;ingrid@fjord.test\n")
    (ws / "people.csv").write_text("name,position,email\nOla Nordmann,Plant Buyer,ola@buyer.test\n")
    wb = openpyxl.Workbook()
    wb.active.append(["order_ref", "qty"])
    wb.active.append(["OR-55123", 1200])
    wb.save(ws / "orders.xlsx")
    with session() as s:
        s.add(Customer(id="widgetco", name="Widget Co", workspace_path=str(ws)))
    a = registry.hire_agent(AgentSpec(id="lea", name="Lea", title="Liaison", role="liaison", system_prompt="x"),
                            by="test", reason="test")
    out = tmp_path / "interviews"
    out.mkdir()
    (out / "README.md").write_text("# Log\n\n## Index\n\n_No exchanges yet._\n\n## Other\n\nkept\n")
    return a, out


def add_thread(subject, msgs, name="Ola Nordmann", kind="customer", dry=False):
    with session() as s:
        t = MailThread(customer_id="widgetco", counterpart_address="ola@buyer.test", counterpart_name=name,
                       kind=kind, subject=subject)
        s.add(t)
        s.flush()
        for i, (direction, text) in enumerate(msgs):
            s.add(MailMessage(thread_id=t.id, direction=direction, from_address="x@y.test", to_address="ola@buyer.test",
                              subject=subject, text=text, agent_id="lea" if direction == "out" else None, dry_run=dry,
                              at=datetime(2026, 12, 11, 19, i, tzinfo=UTC)))


def test_export_scrubs_data_and_keeps_words(shop):
    _, out = shop
    add_thread("Fjord Fasteners order OR-55123", [
        ("out", ("Dear Ola,\nIs order OR-55123 (1,200 bolts, EUR 4,500) from Fjord Fasteners AS on time? "
                 "Ingrid at Fjord said PO4500990017 ships Friday.")),
        ("in", "hi lea. fjord is always late, ask ingrid. reach me at ola@buyer.test. in 2026 we fix it.\nola")])
    add_thread("never sent", [("out", "dry run only")], dry=True)
    [path] = export.export(out)
    text = path.read_text()
    assert path.name == "widgetco-on.md" and text.startswith("# Ola Nordmann (ON), Plant Buyer")
    assert "@" not in text and "[address]" in text
    for leak in ("Fjord", "fjord", "OR-55123", "1,200", "4,500", "Ingrid", "ingrid", "4500990017"):
        assert leak not in text, leak
    assert "the bolts vendor in NO" in text and "[an order number]" in text and "[a quantity] bolts" in text
    assert "[an amount]" in text and "a contact at the bolts vendor in NO" in text
    assert "hi lea." in text and "is always late" in text and "in 2026 we fix it" in text  # words and years stay
    assert "Dear Ola," in text  # the customer's own people keep their names
    assert "Sent by Lea, Liaison (AI agent)" in text and "Reply from Ola Nordmann (Plant Buyer)" in text
    assert "20:00" in text  # Berlin time
    assert "never sent" not in text
    readme = (out / "README.md").read_text()
    assert "`widgetco-on.md` | Ola Nordmann, Plant Buyer | 1 thread(s), 2 message(s)" in readme
    assert "_No exchanges yet._" not in readme and "## Other\n\nkept" in readme


def test_rerun_keeps_notes_and_scrubs_them(shop):
    _, out = shop
    add_thread("Status", [("out", "Status please."), ("in", "fine")])
    [path] = export.export(out)
    path.write_text(path.read_text() + "\n## Notes\n\nFjord Fasteners keeps slipping; OR-55123 matters.\n")
    add_thread("Second", [("out", "And now?"), ("in", "still fine")])
    [path] = export.export(out)
    text = path.read_text()
    assert text.count("mail-export:start") == 1 and "## Notes" in text and "still fine" in text
    assert "Fjord" not in text and "OR-55123" not in text and "keeps slipping" in text
    assert "1 thread(s)" not in (out / "README.md").read_text()


def test_scrubber_without_workspace_still_hides_ids_and_addresses():
    sc = export.build_scrubber(None)
    assert sc.scrub("Mail a@b.test about SHP-2026-04287, 20,000 pcs, USD 1.3M, at 05:45 in 2026") == \
        "Mail [address] about [a reference], [a quantity] pcs, [an amount], at 05:45 in 2026"
