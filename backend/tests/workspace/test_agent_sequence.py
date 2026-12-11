"""An agent-style walk through a workspace it has never seen: look around, load two
tables, find a key they share, join them, read a contract. The script knows no file,
column or folder name; it discovers them from what the tools return. It runs on a
made-up manufacturer with its own layout, and on the first customer's real data."""
import re

import pytest

from app.core.tools import ToolContext
from app.workspace import files, tables, tools

from .conftest import REAL_DATA, make_text_pdf, make_xlsx


async def walk(ctx: ToolContext) -> dict:
    customer = files.customer_for(ctx)
    top = await tools.list_files(ctx, tools.ListFilesArgs())
    assert "files" in top

    # 1. Find tabular files and load the bigger ones.
    listing = await tools.list_files(ctx, tools.ListFilesArgs(pattern="*.csv"))
    csvs = re.findall(r"^(\S.*\.csv)  ", listing, re.MULTILINE)
    assert len(csvs) >= 2, listing
    sizes = {f.path: f.bytes for f in files.known_files(customer.id)}
    loaded = []
    for path in sorted(csvs, key=lambda p: -sizes[p])[:6]:
        out = await tools.load_table(ctx, tools.LoadTableArgs(path=path))
        assert out.startswith("table ")
        loaded += tables.load(customer, path)

    # 2. Find two tables with a column whose values overlap: that is a join key.
    best = None
    for i, a in enumerate(loaded):
        for b in loaded[i + 1:]:
            for ca in a.columns:
                for cb in b.columns:
                    if ca["type"] != cb["type"] or ca["distinct"] < 3 or cb["distinct"] < 3:
                        continue
                    n = tables.query(customer, f'SELECT count(*) FROM (SELECT DISTINCT "{ca["name"]}" k FROM {a.name}) x '
                                               f'JOIN (SELECT DISTINCT "{cb["name"]}" k FROM {b.name}) y USING (k)').rows[0][0]
                    score = n / min(ca["distinct"], cb["distinct"])
                    if n >= 3 and (best is None or score > best[0]):
                        best = (score, a, ca["name"], b, cb["name"])
    assert best, "no two tables share a key"
    _, a, ka, b, kb = best
    joined = await tools.sql(ctx, tools.SqlArgs(
        query=f'SELECT count(*) AS matched, count(DISTINCT x."{ka}") AS keys FROM {a.name} x JOIN {b.name} y ON x."{ka}" = y."{kb}"'))
    matched = int(joined.splitlines()[1].split(" | ")[0])
    assert matched > 0

    # 3. Read a document: the first PDF that has a text layer.
    pdfs = re.findall(r"^(\S.*\.pdf)  ", await tools.list_files(ctx, tools.ListFilesArgs(pattern="*contract*/*.pdf")), re.MULTILINE) \
        or re.findall(r"^(\S.*\.pdf)  ", await tools.list_files(ctx, tools.ListFilesArgs(pattern="*.pdf")), re.MULTILINE)
    assert pdfs
    text = ""
    for path in pdfs[:8]:
        from app.workspace import documents
        doc = documents.inspect(files.safe_path(customer, path))
        if not all(p.scanned for p in doc.pages):
            text = await tools.read_document(ctx, tools.ReadDocumentArgs(path=path, pages="1-2"))
            break
    assert "<document-" in text and len(text) > 300
    desc = await tools.describe_tables(ctx, tools.DescribeTablesArgs())
    return {"tables": [t.name for t in loaded], "join": (a.name, ka, b.name, kb), "matched": matched,
            "document": text.split(" ", 1)[0], "describe": desc}


async def test_second_customer_with_a_different_layout(clean_db, tmp_path, monkeypatch, fake_llm):
    """A furniture maker: German headers, semicolons, decimal commas, a workbook, a contract."""
    monkeypatch.setenv("WORKSPACE_DB_DIR", str(tmp_path / "duck"))
    root = tmp_path / "moebel"
    (root / "Einkauf" / "Bestellungen").mkdir(parents=True)
    (root / "Lieferanten" / "Vertraege").mkdir(parents=True)
    orders = ["Bestellnr;Lieferant;Artikel;Menge;Einzelpreis;Bestelldatum"]
    orders += [f"B-{1000 + i};L{i % 4 + 1:03d};HOLZ-{i % 5};{10 * (i + 1)};{12 + i},50;{i % 28 + 1:02d}.03.2026" for i in range(40)]
    (root / "Einkauf" / "Bestellungen" / "bestellungen_2026.csv").write_text("\n".join(orders) + "\n", encoding="cp1252")
    sup = ["Nr\tName\tLand\tZahlungsziel"] + [f"L{i:03d}\tHolzwerk {i}\tDE\t{30 + i}" for i in range(1, 5)]
    (root / "Lieferanten" / "stamm.csv").write_text("\n".join(sup) + "\n")
    make_xlsx(root / "Einkauf" / "Planung.xlsx", {"KW12": [["Artikel", "Bedarf"], ["HOLZ-1", 500]],
                                                 "KW13": [["Artikel", "Bedarf"], ["HOLZ-2", 700]]})
    make_text_pdf(root / "Lieferanten" / "Vertraege" / "Rahmenvertrag_L001.pdf",
                  ["Rahmenvertrag\n§ 4 Preise: Die Preise gelten fest bis zum 31.12.2026. Preisänderungen bedürfen "
                   "der Schriftform.\n§ 7 Vertragsstrafe: 0,5 % des Auftragswertes je angefangener Woche Verzug, "
                   "höchstens 5 %.\n" + "Weitere Bestimmungen folgen. " * 20])
    files.add_customer("moebel", "Möbelwerk Nord", root)
    ctx = ToolContext(agent_id="tester", customer_id="moebel")

    result = await walk(ctx)
    assert set(result["tables"]) == {"bestellungen_2026", "stamm"}
    assert {result["join"][1], result["join"][3]} == {"lieferant", "nr"} and result["matched"] == 40
    assert "Rahmenvertrag_L001.pdf" in result["document"] and fake_llm.calls == []

    [orders_t] = tables.load(files.get_customer("moebel"), "Einkauf/Bestellungen/bestellungen_2026.csv")
    types = {c["name"]: c["type"] for c in orders_t.columns}
    assert types == {"bestellnr": "VARCHAR", "lieferant": "VARCHAR", "artikel": "VARCHAR", "menge": "BIGINT",
                     "einzelpreis": "DOUBLE", "bestelldatum": "DATE"}
    out = await tools.load_table(ctx, tools.LoadTableArgs(path="Einkauf/Planung.xlsx"))
    assert "table planung__kw12" in out and "table planung__kw13" in out
    total = await tools.sql(ctx, tools.SqlArgs(
        query="SELECT s.name, round(sum(b.menge * b.einzelpreis), 2) FROM bestellungen_2026 b "
              "JOIN stamm s ON s.nr = b.lieferant GROUP BY 1 ORDER BY 1"))
    assert "Holzwerk 1" in total and "(4 rows)" in total


@pytest.mark.skipif(not REAL_DATA.is_dir(), reason="portal data not synced")
async def test_first_customer_real_data(clean_db, tmp_path, monkeypatch, fake_llm):
    monkeypatch.setenv("WORKSPACE_DB_DIR", str(tmp_path / "duck"))
    files.add_customer("real", "Real", REAL_DATA)
    result = await walk(ToolContext(agent_id="tester", customer_id="real"))
    assert len(result["tables"]) >= 2 and result["matched"] > 50
    assert fake_llm.calls == []  # a text-layer document costs nothing
