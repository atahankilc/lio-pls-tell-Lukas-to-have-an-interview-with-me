"""The common data model per customer (D-032): its tables mapped onto canonical views cv_<entity>.

A model writes one SELECT per source table; code types the columns, checks the result (compiles, fill
rates, parse rates, joins) and only then creates the view. Nothing here knows a customer's layout.
"""
import asyncio
import hashlib
import json
import logging
from pathlib import Path

from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import now
from app.detect.models import EntityMapping

log = logging.getLogger("detect.mapping")

SEEDS = Path(__file__).parent / "seeds"
MODEL = "mid"
REQUIRED_FILL = 0.9
PARSE_OK = 0.95
JOIN_OK = 0.5
TYPED = {"number": "COALESCE(TRY_CAST({x} AS DOUBLE), num({x}))", "date": "dt({x})",
         "text": "NULLIF(trim(CAST({x} AS VARCHAR)), '')"}


def entities() -> list[dict]:
    return json.loads((SEEDS / "entities.json").read_text())["entities"]


def source_tables(customer) -> list:
    """The customer's own tables, one per source file and sheet (agents may have loaded a file twice)."""
    from app.workspace import tables
    out, seen = [], set()
    for t in sorted(tables.list_tables(customer), key=lambda t: (len(t.name), t.name)):
        if t.source.startswith(tables.DERIVED_PREFIX) or t.name.startswith(("cv_", "doc_")):
            continue
        key = (t.source, t.sheet)
        if key in seen:
            continue
        seen.add(key)
        out.append(t)
    return sorted(out, key=lambda t: t.name)


def fingerprint(tabs: list) -> str:
    return hashlib.sha1(json.dumps([(t.name, t.source, t.rows, [c["name"] for c in t.columns]) for t in tabs]).encode()
                        ).hexdigest()[:16]


def _profile(tabs: list) -> str:
    parts = []
    for t in tabs:
        cols = "; ".join(f"{c['name']} {c['type']} e.g. {', '.join(str(x) for x in (c.get('examples') or [])[:3])}"
                         for c in t.columns)
        parts.append(f"- table {t.name} ({t.rows} rows, from {t.source}{f' sheet {t.sheet}' if t.sheet else ''}): {cols}")
    return "\n".join(parts)


SYSTEM = """\
You map a manufacturer's own data tables onto one entity of a common data model, so that the same checks \
can run for every customer. You get the entity with its columns and the profiles of all tables (columns, types, \
example values). Write DuckDB SQL.

- sources: one entry per table that holds rows of this entity (several exports of the same thing, e.g. an old \
and a new system, are all sources). For each, select_sql is one SELECT over that table that returns exactly the \
entity's column names (alias every column; use NULL AS <name> for columns the table does not have). Leave a \
table out if it does not hold this entity's rows (a summary, a copy of another source, or a plan when the entity is \
not a plan). A value the table has no column for but its name or source file states (the week a plan covers, the \
supplier a file belongs to) may be written as a literal in that table's SELECT.
- Normalise in the SELECT so that all sources agree: identifiers in one form (if one export pads or prefixes \
order numbers and the other does not, make them equal; line numbers without leading zeros), status words or \
codes mapped to open, closed or cancelled, yes/no flags as 'yes'/'no'. Numbers: plain columns as they are; text \
with a comma decimal or thousands separators through num(x). Dates: through dt(x) unless already DATE. Macros \
available: nk(x) (lowercase alphanumeric key), num(x), dt(x). You may join a lookup table (e.g. supplier names to \
ids) inside a SELECT.
- notes: what you could not map and why, and any assumption a person should check.
Use only tables and columns from the profiles. Table names are identifiers; quote them with double quotes if \
needed."""

REPAIR = "These SELECTs failed. Fix them and return the full answer again.\n{errors}"


def _schema() -> dict:
    return {"type": "object", "properties": {
        "sources": {"type": "array", "items": {"type": "object", "properties": {
            "table": {"type": "string"}, "select_sql": {"type": "string"}}, "required": ["table", "select_sql"]}},
        "notes": {"type": "array", "items": {"type": "string"}}}, "required": ["sources", "notes"]}


def _entity_text(e: dict) -> str:
    cols = "\n".join(f"- {c['name']} ({c['type']}{', required' if c['required'] else ''}): {c['help']}" for c in e["columns"])
    return f"Entity {e['key']}: {e['description']}\nColumns:\n{cols}"


def _branch(e: dict, src: dict, drop: set[str] | None = None) -> str:
    drop = drop or set()
    cols = ", ".join(("NULL" if c["name"] in drop else TYPED[c["type"]].format(x=f'"{c["name"]}"'))
                     + (f"::{'DOUBLE' if c['type'] == 'number' else 'DATE' if c['type'] == 'date' else 'VARCHAR'}")
                     + f' AS "{c["name"]}"' for c in e["columns"])
    table = src["table"].replace("'", "")
    return f"SELECT {cols}, '{table}' AS source FROM ({src['select_sql'].strip().rstrip(';')})"


def _try(customer_id: str, sql: str) -> str | None:
    from app.workspace import tables
    try:
        tables.execute(customer_id, f"SELECT count(*) FROM ({sql})", fetch=True)
        return None
    except Exception as e:  # noqa: BLE001  any SQL error is reported back to the model
        return str(e).split("\n")[0][:300]


async def _propose(customer_id: str, e: dict, profile: str, repair: str = "") -> tuple[dict, float, str]:
    from app.runtime import llm
    user = f"{_entity_text(e)}\n\nTables:\n{profile}" + (f"\n\n{repair}" if repair else "")
    res = await llm.call(model=MODEL, system=SYSTEM, messages=[{"role": "user", "content": user}],
                         name="map-entity", json_schema=_schema(), max_tokens=8000,
                         metadata={"customer_id": customer_id, "entity": e["key"]})
    return json.loads(res.text), res.cost_usd, res.model


def _check(customer_id: str, e: dict, branches: list[tuple[dict, str]]) -> tuple[dict, set[str], list[str]]:
    """Fill and parse rates over the union; returns checks, columns to null out, notes."""
    from app.workspace import tables
    union = " UNION ALL ".join(sql for _, sql in branches)
    names = [c["name"] for c in e["columns"]]
    row = tables.execute(customer_id, "SELECT count(*), " + ", ".join(f'count("{n}")' for n in names) + f" FROM ({union})",
                         fetch=True)[0]
    total, filled = row[0], dict(zip(names, row[1:], strict=True))
    checks = {"rows": total, "fill": {n: round(filled[n] / total, 3) if total else 0 for n in names}, "parse": {}}
    drop, notes = set(), []
    # parse rate: values present in the model's SELECT that our typing could not read
    for c in e["columns"]:
        if c["type"] == "text":
            continue
        raw = typed = 0
        for src, _ in branches:
            q = (f'SELECT count("{c["name"]}"), count({TYPED[c["type"]].format(x=chr(34) + c["name"] + chr(34))}) '
                 f"FROM ({src['select_sql'].strip().rstrip(';')})")
            try:
                r = tables.execute(customer_id, q, fetch=True)[0]
                raw, typed = raw + r[0], typed + r[1]
            except Exception:  # noqa: BLE001, S112  (a branch that fails here was already reported)
                continue
        rate = typed / raw if raw else 1.0
        checks["parse"][c["name"]] = round(rate, 3)
        if raw and rate < PARSE_OK:
            drop.add(c["name"])
            notes.append(f"{c['name']}: only {rate:.0%} of the values read as {c['type']}; left empty")
    for c in e["columns"]:
        if c["required"] and checks["fill"][c["name"]] < REQUIRED_FILL:
            notes.append(f"{c['name']} (required) is filled in only {checks['fill'][c['name']]:.0%} of rows")
    return checks, drop, notes


async def map_entity(customer, e: dict, tabs: list) -> dict:
    from app.workspace import tables
    profile = _profile(tabs)
    known = {t.name for t in tabs}
    out, cost, model = await _propose(customer.id, e, profile)
    notes = list(out.get("notes") or [])
    for attempt in range(2):
        srcs = [s for s in out.get("sources") or [] if s.get("table") in known and s.get("select_sql")]
        errors = {s["table"]: err for s in srcs if (err := _try(customer.id, _branch(e, s)))}
        if not errors or attempt == 1:
            break
        out, c2, model = await _propose(customer.id, e, profile, REPAIR.format(
            errors="\n".join(f"- {t}: {m}" for t, m in errors.items())))
        cost += c2
        notes = list(out.get("notes") or [])
    good = [s for s in srcs if s["table"] not in errors]
    notes += [f"source {t} left out: {m}" for t, m in errors.items()]
    view = f"cv_{e['key']}"
    status, checks = "none", {}
    if good:
        branches = [(s, _branch(e, s)) for s in good]
        checks, drop, more = _check(customer.id, e, branches)
        notes += more
        body = " UNION ALL ".join(_branch(e, s, drop) for s in good)
        missing_required = [c["name"] for c in e["columns"] if c["required"]
                            and (c["name"] in drop or checks["fill"].get(c["name"], 0) < REQUIRED_FILL)]
        status = "failed" if missing_required else ("partial" if drop else "ok")
        tables.execute(customer.id, f"CREATE OR REPLACE VIEW {view} AS {body}")
    else:
        cols = ", ".join(f'NULL::{"DOUBLE" if c["type"] == "number" else "DATE" if c["type"] == "date" else "VARCHAR"} '
                         f'AS "{c["name"]}"' for c in e["columns"])
        tables.execute(customer.id, f"CREATE OR REPLACE VIEW {view} AS SELECT {cols}, NULL::VARCHAR AS source WHERE false")
        body = ""
        notes.append("no table holds rows of this entity")
    return {"entity": e["key"], "status": status, "sql": body, "sources": [s["table"] for s in good], "checks": checks,
            "notes": notes, "model": model, "cost_usd": cost}


def _join_check(customer_id: str, results: dict) -> None:
    """Receipts must find their order lines; the share goes into the receipt mapping's checks."""
    from app.workspace import tables
    r, p = results.get("goods_receipt"), results.get("purchase_order_line")
    if not r or not p or r["status"] == "none" or p["status"] == "none":
        return
    row = tables.execute(customer_id, """SELECT count(*), count(p.order_no) FROM cv_goods_receipt g
        LEFT JOIN (SELECT DISTINCT nk(order_no) AS o, nk(line) AS l, order_no FROM cv_purchase_order_line) p
        ON p.o = nk(g.order_no) AND p.l = nk(g.line)""", fetch=True)[0]
    share = round(row[1] / row[0], 3) if row[0] else 0
    r["checks"]["joins_order_lines"] = share
    if share < JOIN_OK:
        r["notes"].append(f"only {share:.0%} of receipts find their order line; checks that join them see little")
        if r["status"] == "ok":
            r["status"] = "partial"


async def refresh(customer_id: str, force: bool = False) -> dict:
    """Map every entity again when the customer's tables changed. Returns per-entity status."""
    from app.workspace import files
    customer = files.get_customer(customer_id)
    tabs = await asyncio.to_thread(source_tables, customer)
    if not tabs:
        return {"skipped": "no tables loaded"}
    fp = fingerprint(tabs)
    with session() as s:
        have = {m.entity: m for m in s.scalars(select(EntityMapping).where(EntityMapping.customer_id == customer_id))}
    if not force and have and all(m.fingerprint == fp for m in have.values()) and len(have) == len(entities()):
        return {"unchanged": True}
    results = {}
    for r in await asyncio.gather(*(map_entity(customer, e, tabs) for e in entities()), return_exceptions=True):
        if isinstance(r, Exception):
            log.warning("mapping failed: %s", r)
            continue
        results[r["entity"]] = r
    await asyncio.to_thread(_join_check, customer_id, results)
    with session() as s:
        for key, r in results.items():
            m = s.scalars(select(EntityMapping).where(EntityMapping.customer_id == customer_id,
                                                      EntityMapping.entity == key)).first()
            if m is None:
                m = EntityMapping(customer_id=customer_id, entity=key)
                s.add(m)
            m.sql, m.sources, m.fingerprint, m.status = r["sql"], r["sources"], fp, r["status"]
            m.checks, m.notes, m.model, m.cost_usd, m.mapped_at = r["checks"], r["notes"], r["model"], r["cost_usd"], now()
    summary = {k: {"status": r["status"], "sources": r["sources"], "rows": r["checks"].get("rows", 0)}
               for k, r in results.items()}
    events.emit("mapping.updated", customer_id=customer_id, entities=summary,
                cost_usd=round(sum(r["cost_usd"] for r in results.values()), 4))
    return summary


def status(customer_id: str) -> dict[str, EntityMapping]:
    with session() as s:
        return {m.entity: m for m in s.scalars(select(EntityMapping).where(EntityMapping.customer_id == customer_id))}
