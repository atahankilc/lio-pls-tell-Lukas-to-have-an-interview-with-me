import os
import time

import pytest

from app.core.tools import ToolError
from app.workspace import tables, tools

from .conftest import REAL_DATA, make_xlsx

needs_data = pytest.mark.skipif(not REAL_DATA.is_dir(), reason="portal data not synced")


def cols(info):
    return {c["name"]: c for c in info.columns}


def test_semicolon_decimal_comma_us_dates_and_leading_zeros(ws):
    customer, root, _ = ws
    (root / "old.csv").write_bytes(
        "Beleg;Pos;Lieferant;Preis;Menge;Datum;Währung\r\n"
        "4500001;00010;19;3,3300;1000;08/16/2024;EUR\r\n"
        "4500002;00020;7;21,0100;250;12/31/2024;EUR\r\n"
        "4500003;00010;19;1.234,50;10;01/02/2025;USD\r\n".encode("cp1252"))
    [t] = tables.load(customer, "old.csv")
    c = cols(t)
    assert t.rows == 3 and t.name == "old"
    assert c["beleg"]["type"] == "BIGINT"
    assert c["pos"]["type"] == "VARCHAR" and "leading zeros" in c["pos"]["note"]
    assert c["preis"]["type"] == "DOUBLE" and "decimal comma" in c["preis"]["note"]
    assert c["datum"]["type"] == "DATE" and "%m/%d/%Y" in c["datum"]["note"]
    assert c["wahrung"]["original"] == "Währung"  # cp1252 decoded, name made SQL-friendly
    r = tables.query(customer, "SELECT pos, preis, datum FROM old ORDER BY beleg")
    assert [str(v) for v in r.rows[0]] == ["00010", "3.33", "2024-08-16"]
    assert r.rows[2][1] == 1234.5 and str(r.rows[1][2]) == "2024-12-31"


def test_ambiguous_values_stay_text(ws):
    customer, root, _ = ws
    (root / "amb.csv").write_text(
        "id,when,amount,qty\n"
        "A1,01/02/2024,\"1,500\",1.5\n"
        "A2,03/04/2024,\"2,000\",2.25\n")
    [t] = tables.load(customer, "amb.csv")
    c = cols(t)
    assert c["when"]["type"] == "VARCHAR" and "day and month" in c["when"]["note"]
    assert c["amount"]["type"] == "VARCHAR" and "thousands" in c["amount"]["note"]
    assert c["qty"]["type"] == "DOUBLE"


def test_day_month_order_borrowed_from_sibling_column(ws):
    customer, root, _ = ws
    (root / "d.csv").write_text("a;b\n01.02.2024;25.02.2024\n03.04.2024;26.04.2024\n")
    (root / "e.csv").write_text("ordered|due\n01/02/2024|02/25/2024\n03/04/2024|04/26/2024\n")
    [d] = tables.load(customer, "d.csv")
    [e] = tables.load(customer, "e.csv")
    assert cols(d)["a"]["type"] == "DATE" and cols(e)["ordered"]["type"] == "DATE"
    assert "another column" in cols(e)["ordered"]["note"]
    assert str(tables.query(customer, "SELECT a FROM d LIMIT 1").rows[0][0]) == "2024-02-01"
    assert str(tables.query(customer, "SELECT ordered FROM e LIMIT 1").rows[0][0]) == "2024-01-02"


def test_iso_timestamps_and_blank_cells(ws):
    customer, root, _ = ws
    (root / "t.tsv").write_text("ref\tat\tnote\nX\t2026-01-05T10:00:00+01:00\t\nY\t2026-01-06T11:30:00+01:00\t  late \n")
    [t] = tables.load(customer, "t.tsv")
    c = cols(t)
    assert c["at"]["type"] == "TIMESTAMPTZ" and c["note"]["nulls"] == 1
    assert tables.query(customer, "SELECT note FROM t WHERE ref = 'Y'").rows == [("late",)]


def test_xlsx_with_several_sheets_and_title_rows(ws):
    customer, root, _ = ws
    make_xlsx(root / "book.xlsx", {
        "Plan": [["Weekly plan, status Friday"], [], ["Item", "Qty", "Due"], ["P-1", 10, "2026-03-01"], ["P-2", 20.5, "2026-03-02"]],
        "Notes": [["Note"], ["first"], ["second"]],
        "Empty": [],
    })
    infos = tables.load(customer, "book.xlsx")
    by = {t.name: t for t in infos}
    assert set(by) == {"book__plan", "book__notes", "book__empty"}
    plan = by["book__plan"]
    assert plan.rows == 2 and [c["name"] for c in plan.columns] == ["item", "qty", "due"]
    assert cols(plan)["qty"]["type"] == "DOUBLE" and cols(plan)["due"]["type"] == "DATE"
    assert any("Weekly plan" in n for n in plan.notes)  # the title line is reported, not lost
    assert by["book__notes"].rows == 2
    assert by["book__empty"].status == "skipped"
    # One sheet by name, under a chosen table name.
    [one] = tables.load(customer, "book.xlsx", sheet="Notes", table_name="remarks")
    assert one.name == "remarks" and one.rows == 2
    with pytest.raises(ToolError, match="sheets are"):
        tables.load(customer, "book.xlsx", sheet="Nope")


def test_glob_unions_files_and_names_do_not_collide(ws):
    customer, root, _ = ws
    for name, price in (("s1", "1.5"), ("s2", "2.5")):
        (root / "sup" / name).mkdir(parents=True)
        (root / "sup" / name / "parts.csv").write_text(f"part,price\nP-{name},{price}\n")
    (root / "sup" / "s2" / "parts.csv").write_text("part,price,moq\nP-s2,2.5,100\n")
    [t] = tables.load(customer, "sup/*/parts.csv")
    assert t.name == "parts" and t.rows == 2
    assert [c["name"] for c in t.columns] == ["part", "price", "moq", "source_file"]
    assert any("different column layouts" in n for n in t.notes)
    r = tables.query(customer, "SELECT source_file, moq FROM parts ORDER BY 1")
    assert r.rows == [("sup/s1/parts.csv", None), ("sup/s2/parts.csv", 100)]
    # A single file with the same stem gets its own name.
    [single] = tables.load(customer, "sup/s1/parts.csv")
    assert single.name == "s1_parts"
    with pytest.raises(ToolError, match="no files match"):
        tables.load(customer, "sup/*/nothing.csv")


def test_sql_is_read_only_and_cannot_touch_files(ws):
    customer, root, _ = ws
    (root / "a.csv").write_text("k,v\n1,x\n2,y\n")
    (root / "secret.csv").write_text("s\nhidden\n")
    tables.load(customer, "a.csv")
    for bad in ["DROP TABLE a", "DELETE FROM a", "INSERT INTO a VALUES (3, 'z')", "UPDATE a SET v = 'q'",
                f"SELECT * FROM read_csv('{root / 'secret.csv'}')", f"COPY a TO '{root / 'out.csv'}'",
                "ATTACH 'x.db' AS x", "SELECT 1; SELECT 2", "SET enable_external_access = true"]:
        with pytest.raises(ToolError):
            tables.query(customer, bad)
    assert tables.query(customer, "SELECT count(*) FROM a").rows == [(2,)]
    assert not (root / "out.csv").exists()


async def test_sql_tool_caps_rows_and_explains_errors(ws):
    _customer, root, ctx = ws
    (root / "n.csv").write_text("n\n" + "\n".join(str(i) for i in range(1, 301)) + "\n")
    await tools.load_table(ctx, tools.LoadTableArgs(path="n.csv"))
    out = await tools.sql(ctx, tools.SqlArgs(query="SELECT n FROM n ORDER BY n", max_rows=10))
    assert out.splitlines()[0] == "n" and "showing 10 of 300 rows" in out
    with pytest.raises(ToolError, match="Loaded tables: n"):
        await tools.sql(ctx, tools.SqlArgs(query="SELECT * FROM missing"))
    with pytest.raises(ToolError, match="Candidate bindings|not found"):
        await tools.sql(ctx, tools.SqlArgs(query="SELECT nope FROM n"))


async def test_changed_file_reloads_itself(ws):
    _customer, root, ctx = ws
    p = root / "stock.csv"
    p.write_text("part,qty\nA,1\n")
    first = await tools.load_table(ctx, tools.LoadTableArgs(path="stock.csv"))
    assert "table stock: 1 rows" in first
    again = await tools.load_table(ctx, tools.LoadTableArgs(path="stock.csv"))
    assert "(unchanged)" in again

    p.write_text("part,qty\nA,1\nB,22\n")
    os.utime(p, (time.time() + 5, time.time() + 5))
    out = await tools.sql(ctx, tools.SqlArgs(query="SELECT sum(qty) FROM stock"))
    assert "stock: reloaded" in out and "23" in out

    desc = await tools.describe_tables(ctx, tools.DescribeTablesArgs())
    assert "stock (2 rows, stock.csv): part VARCHAR, qty BIGINT" in desc
    p.unlink()
    out = await tools.sql(ctx, tools.SqlArgs(query="SELECT count(*) FROM stock"))
    assert "is gone" in out and "\n2\n" in out


async def test_load_table_rejects_documents(ws):
    _customer, root, ctx = ws
    (root / "c.pdf").write_bytes(b"%PDF-1.4")
    with pytest.raises(ToolError, match="read_document"):
        await tools.load_table(ctx, tools.LoadTableArgs(path="c.pdf"))
    assert "no tables loaded" in await tools.describe_tables(ctx, tools.DescribeTablesArgs())


# ---- ground truth on the first customer's real exports (skipped when not synced)


def _order_exports():
    return sorted(p.relative_to(REAL_DATA).as_posix() for p in REAL_DATA.rglob("purchase_orders*.csv"))


@needs_data
def test_both_purchase_order_exports_load_with_correct_types(clean_db, tmp_path, monkeypatch):
    from app.workspace import files
    monkeypatch.setenv("WORKSPACE_DB_DIR", str(tmp_path / "duck"))
    customer = files.add_customer("real", "Real", REAL_DATA)
    exports = _order_exports()
    assert len(exports) == 2
    loaded = {rel: tables.load(customer, rel)[0] for rel in exports}
    new = next(t for t in loaded.values() if "po_number" in cols(t))
    old = next(t for t in loaded.values() if "ebeln" in cols(t))
    assert new.rows > 100 and old.rows > 100
    assert "','" in " ".join(new.notes) and "';'" in " ".join(old.notes)  # different delimiters detected

    n, o = cols(new), cols(old)
    assert n["po_number"]["type"] == "BIGINT" and n["unit_price"]["type"] == "DOUBLE"
    assert all(n[c]["type"] == "DATE" for c in ("order_date", "requested_date", "promised_date", "actual_delivery_date"))
    assert n["supplier_id"]["type"] == "VARCHAR"

    assert o["ebelp"]["type"] == "VARCHAR" and "leading zeros" in o["ebelp"]["note"]
    assert o["netpr"]["type"] == "DOUBLE" and "decimal comma" in o["netpr"]["note"]
    assert all(o[c]["type"] == "DATE" and "%m/%d/%Y" in o[c]["note"] for c in ("bedat", "eindt"))

    # Values survived: no price or date was lost in the cast, and both ranges are plausible.
    for t, price, day in ((new, "unit_price", "order_date"), (old, "netpr", "bedat")):
        r = tables.query(customer, f"SELECT count(*) - count({price}), count(*) - count({day}), min({price}), "
                                   f"min({day})::VARCHAR, max({day})::VARCHAR FROM {t.name}").rows[0]
        assert r[0] == 0 and r[1] == 0 and r[2] > 0
        assert "2024" <= r[3][:4] <= r[4][:4] <= "2026"
    # The legacy dates are month-first: the earliest order is in 2024, not misread as another month order.
    first_raw = (REAL_DATA / next(r for r, t in loaded.items() if t is old)).read_text().splitlines()[1].split(";")
    mm, dd, yyyy = first_raw[7].split("/")
    got = tables.query(customer, f"SELECT bedat::VARCHAR FROM {old.name} WHERE ebeln = {first_raw[0]} "
                                 f"AND ebelp = '{first_raw[1]}'").rows[0][0]
    assert got == f"{yyyy}-{mm}-{dd}"
