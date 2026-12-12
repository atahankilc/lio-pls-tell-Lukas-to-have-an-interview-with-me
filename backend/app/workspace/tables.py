"""Tabular files as SQL tables, one DuckDB database per customer.

`load()` turns a CSV, XLSX sheet, JSON or Parquet file (or a glob of same-shaped
files) into a table. Everything is first read as text, then each column gets a
type only when every value supports it:

- digits with a leading zero stay text (they are identifiers);
- a decimal comma or dot is recognised per column, ambiguous cases stay text;
- dates are parsed only when one format fits every value; day/month ambiguity is
  resolved from a sibling column of the same file or left as text.

`query()` runs SQL on a read-only connection with file access switched off, so
it cannot change tables or reach outside the database.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import tempfile
import threading
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path

import duckdb

from app.core.config import settings
from app.core.models import Customer
from app.core.tools import ToolError
from app.workspace import files

META = "_ws_tables"
MAX_GLOB_FILES = 400
QUERY_TIMEOUT_SECONDS = 30
SHEET_EXT = {".xlsx", ".xlsm"}
CSV_EXT = {".csv", ".tsv", ".txt", ".tab", ".dat"}
JSON_EXT = {".json", ".ndjson", ".jsonl"}

_locks: dict[str, threading.RLock] = {}


def db_dir() -> Path:
    return Path(os.environ.get("WORKSPACE_DB_DIR") or settings.data_dir / "workspace-db")


def db_path(customer_id: str) -> Path:
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in customer_id)
    return db_dir() / f"{safe}.duckdb"


@contextmanager
def _connect(customer_id: str, *, read_only: bool = False):
    """One connection at a time per customer; DuckDB does not mix modes on one file."""
    lock = _locks.setdefault(customer_id, threading.RLock())
    with lock:
        path = db_path(customer_id)
        if read_only:
            con = duckdb.connect(str(path), read_only=True,
                                 config={"enable_external_access": "false", "lock_configuration": "true"})
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            con = duckdb.connect(str(path))
            con.execute(f"""CREATE TABLE IF NOT EXISTS {META} (
                table_name VARCHAR PRIMARY KEY, source VARCHAR, sheet VARCHAR, fingerprint VARCHAR,
                loaded_at TIMESTAMP, row_count BIGINT, info VARCHAR, options VARCHAR)""")
        try:
            yield con
        finally:
            con.close()


# ---------------------------------------------------------------- names


def norm_name(raw: object, fallback: str) -> str:
    s = unicodedata.normalize("NFKD", str(raw if raw is not None else "")).encode("ascii", "ignore").decode()
    s = re.sub(r"[^0-9a-zA-Z]+", "_", s).strip("_").lower()
    if not s:
        s = fallback
    if s and s[0].isdigit():
        s = "c_" + s
    return s[:60]


def unique_names(raw: list[object]) -> list[str]:
    out: list[str] = []
    seen: dict[str, int] = {}
    for i, r in enumerate(raw):
        n = norm_name(r, f"col_{i + 1}")
        if n in seen:
            seen[n] += 1
            n = f"{n}_{seen[n]}"
        seen.setdefault(n, 1)
        out.append(n)
    return out


def q(ident: str) -> str:
    return '"' + ident.replace('"', '""') + '"'


# ---------------------------------------------------------------- reading raw text


@dataclass
class Raw:
    """A file (or sheet) as text cells."""
    columns: list[str]
    original: list[str]
    rows: list[tuple]
    notes: list[str] = field(default_factory=list)
    dialect: str = ""


def decode_bytes(data: bytes) -> tuple[str, str]:
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", errors="replace"), "utf-8-sig"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace"), "utf-16"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace"), "cp1252"


def _read_csv(path: Path) -> Raw:
    text, encoding = decode_bytes(path.read_bytes())
    if not text.strip():
        raise ToolError("the file is empty")
    notes: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        utf8 = Path(tmp) / "data.csv"
        utf8.write_text(text, encoding="utf-8", newline="")
        con = duckdb.connect()
        try:
            sn = con.execute(
                "SELECT Delimiter, Quote, Escape, HasHeader, SkipRows FROM sniff_csv(?, sample_size=-1)",
                [str(utf8)]).fetchone()
            delim, quote, escape, header, skip = sn
            opts = {"delim": delim, "header": bool(header), "skip": int(skip or 0)}
            if quote and quote != "(empty)":
                opts["quote"] = quote
            if escape and escape != "(empty)":
                opts["escape"] = escape
            args = ", ".join(f"{k}={_lit(v)}" for k, v in opts.items())
            rel = con.execute(f"SELECT * FROM read_csv(?, all_varchar=true, null_padding=true, {args})", [str(utf8)])
            original = [d[0] for d in rel.description]
            rows = rel.fetchall()
            if not header:
                notes.append("no header row detected; columns are named col_1, col_2, ...")
                original = [""] * len(original)
            dialect = f"delimiter {delim!r}, encoding {encoding}"
        except duckdb.Error as e:
            original, rows, delim = _read_csv_python(text)
            dialect = f"delimiter {delim!r}, encoding {encoding}"
            notes.append(f"read with the fallback parser ({str(e).splitlines()[0][:120]})")
        finally:
            con.close()
    return Raw(unique_names(original), [str(o) for o in original], rows, notes, dialect)


def _read_csv_python(text: str) -> tuple[list[str], list[tuple], str]:
    sample = text[:65536]
    try:
        delim = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        first = sample.splitlines()[0] if sample.splitlines() else ""
        delim = max(",;\t|", key=first.count)
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=delim) if any(c.strip() for c in r)]
    if not rows:
        raise ToolError("the file has no rows")
    width = max(len(r) for r in rows)
    header = rows[0] + [""] * (width - len(rows[0]))
    body = [tuple((r + [None] * width)[:width]) for r in rows[1:]]
    return header, body, delim


def _lit(v: object) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    return "'" + str(v).replace("'", "''") + "'"


def _cell(v: object) -> str | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() and abs(v) < 1e15 else repr(v)
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, datetime):
        return v.date().isoformat() if v.time() == time(0) else v.isoformat(sep=" ")
    if isinstance(v, (date, time)):
        return v.isoformat()
    s = str(v).strip()
    return s or None


def sheet_names(path: Path) -> list[str]:
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


def sheet_grid(path: Path, sheet: str) -> list[list[str | None]]:
    """A sheet as text cells, without trailing empty rows and columns."""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        if sheet not in wb.sheetnames:
            raise ToolError(f"no sheet {sheet!r}; sheets are: {', '.join(wb.sheetnames)}")
        grid = [[_cell(v) for v in row] for row in wb[sheet].iter_rows(values_only=True)]
    finally:
        wb.close()
    while grid and not any(grid[-1]):
        grid.pop()
    width = max((max((i + 1 for i, v in enumerate(r) if v is not None), default=0) for r in grid), default=0)
    return [(r + [None] * width)[:width] for r in grid]


def _read_sheet(path: Path, sheet: str, header_row: int | None) -> Raw:
    grid = sheet_grid(path, sheet)
    if not grid:
        raise ToolError(f"sheet {sheet!r} is empty")
    notes: list[str] = []
    if header_row is not None:
        if not 1 <= header_row <= len(grid):
            raise ToolError(f"header_row {header_row} is outside the sheet (1 to {len(grid)})")
        h = header_row - 1
    else:
        h = _guess_header(grid)
    above = [" | ".join(c for c in r if c) for r in grid[:h] if any(r)]
    if above:
        notes.append(f"header found in row {h + 1}; lines above it are not in the table: "
                     + " // ".join(x[:160] for x in above[:6]))
    header = grid[h]
    keep = [i for i in range(len(header)) if header[i] is not None or any(r[i] is not None for r in grid[h + 1:])]
    original = [header[i] or "" for i in keep]
    rows = [tuple(r[i] for i in keep) for r in grid[h + 1:] if any(r[i] is not None for i in keep)]
    return Raw(unique_names(original), original, rows, notes, f"sheet {sheet!r}")


def _guess_header(grid: list[list[str | None]]) -> int:
    """The first row that is about as wide as the widest row. Title lines above a
    table are narrower than the table."""
    head = grid[:40]
    counts = [sum(v is not None for v in r) for r in head]
    need = max(1, int(max(counts) * 0.7 + 0.5))
    for i, n in enumerate(counts):
        if n >= need:
            return i
    return 0


# ---------------------------------------------------------------- type inference

_INT = r"[+-]?\d+"
_DATE_FORMATS = [  # (strptime format, family, has time)
    ("%d.%m.%Y", "dmy", False), ("%d/%m/%Y", "dmy", False), ("%d-%m-%Y", "dmy", False),
    ("%m/%d/%Y", "mdy", False), ("%m-%d-%Y", "mdy", False), ("%m.%d.%Y", "mdy", False),
    ("%Y/%m/%d", "ymd", False), ("%Y.%m.%d", "ymd", False), ("%Y%m%d", "ymd", False),
    ("%d.%m.%y", "dmy", False), ("%d/%m/%y", "dmy", False), ("%m/%d/%y", "mdy", False),
    ("%d-%b-%Y", "dmy", False), ("%d %b %Y", "dmy", False), ("%d %B %Y", "dmy", False),
    ("%b %d, %Y", "mdy", False), ("%B %d, %Y", "mdy", False),
    ("%d.%m.%Y %H:%M", "dmy", True), ("%d.%m.%Y %H:%M:%S", "dmy", True),
    ("%d/%m/%Y %H:%M", "dmy", True), ("%d/%m/%Y %H:%M:%S", "dmy", True),
    ("%m/%d/%Y %H:%M", "mdy", True), ("%m/%d/%Y %H:%M:%S", "mdy", True),
    ("%m/%d/%Y %I:%M %p", "mdy", True), ("%Y/%m/%d %H:%M:%S", "ymd", True),
]


@dataclass
class Col:
    name: str
    original: str
    type: str = "VARCHAR"
    expr: str = ""
    note: str = ""
    pending: dict | None = None  # undecided until the whole file has been looked at


def _infer(con: duckdb.DuckDBPyConnection, stage: str, cols: list[Col]) -> None:
    """Decide a type and a cast expression for every column of the staged text table."""
    for c in cols:
        v = f"nullif(trim({q(c.name)}), '')"
        c.expr = v
        st = con.execute(f"""
            SELECT count(v), count(DISTINCT v), max(length(v)), min(length(v)),
              count(*) FILTER (regexp_full_match(v, '{_INT}')),
              count(*) FILTER (regexp_full_match(v, '[+-]?0\\d+')),
              count(*) FILTER (regexp_full_match(v, '[+-]?\\d*\\.\\d+')),
              count(*) FILTER (regexp_full_match(v, '[+-]?\\d+\\.\\d{{3}}')),
              count(*) FILTER (regexp_full_match(v, '[+-]?\\d*,\\d+')),
              count(*) FILTER (regexp_full_match(v, '[+-]?\\d+,\\d{{3}}')),
              count(*) FILTER (regexp_full_match(v, '[+-]?\\d{{1,3}}(\\.\\d{{3}})+(,\\d+)?')),
              count(*) FILTER (regexp_full_match(v, '[+-]?\\d{{1,3}}(\\.\\d{{3}})+,\\d+')),
              count(*) FILTER (regexp_full_match(v, '[+-]?\\d{{1,3}}(,\\d{{3}})+(\\.\\d+)?')),
              count(*) FILTER (regexp_full_match(v, '[+-]?\\d{{1,3}}(,\\d{{3}})+\\.\\d+')),
              count(*) FILTER (regexp_full_match(v, '\\d{{4}}-\\d{{2}}-\\d{{2}}') AND try_cast(v AS DATE) IS NOT NULL),
              count(*) FILTER (regexp_full_match(v, '\\d{{4}}-\\d{{2}}-\\d{{2}}[T ]\\d{{2}}:\\d{{2}}.*')
                               AND try_cast(v AS TIMESTAMP) IS NOT NULL),
              count(*) FILTER (regexp_full_match(v, '\\d{{4}}-\\d{{2}}-\\d{{2}}[T ]\\d{{2}}:\\d{{2}}.*([+-]\\d{{2}}:?\\d{{2}}|Z)')
                               AND try_cast(v AS TIMESTAMPTZ) IS NOT NULL)
            FROM (SELECT {v} AS v FROM {stage})""").fetchone()
        (n, _distinct, maxlen, minlen, n_int, n_lead0, n_dot, n_dot3, n_comma, n_comma3,
         n_eu, n_eu_both, n_us, n_us_both, n_isodate, n_isots, n_isotz) = st
        if not n:
            c.note = "empty"
            continue
        if n_int == n:
            if n_lead0:
                c.note = "digits kept as text (leading zeros)"
            elif maxlen > 18:
                c.note = "digits kept as text (too long for a number)"
            elif maxlen == 8 and minlen == 8 and _try_date(con, stage, c, v, n, only=("%Y%m%d",)):
                pass
            else:
                c.type, c.expr = "BIGINT", f"try_cast({v} AS BIGINT)"
            continue
        if n_isodate == n:
            c.type, c.expr = "DATE", f"try_cast({v} AS DATE)"
            continue
        if n_isotz == n:
            c.type, c.expr = "TIMESTAMPTZ", f"try_cast({v} AS TIMESTAMPTZ)"
            continue
        if n_isots == n:
            c.type, c.expr = "TIMESTAMP", f"try_cast({v} AS TIMESTAMP)"
            continue
        if n_dot and n_int + n_dot == n:
            c.pending = {"mark": ".", "ambiguous": n_dot3 == n_dot, "v": v}
            continue
        if n_comma and n_int + n_comma == n:
            c.pending = {"mark": ",", "ambiguous": n_comma3 == n_comma, "v": v}
            continue
        if n_eu_both and n_int + n_comma + n_eu >= n and _all_match(
                con, stage, v, n, r"[+-]?(\d+|\d{1,3}(\.\d{3})+)(,\d+)?"):
            c.type, c.note = "DOUBLE", "decimal comma, dot as thousands separator"
            c.expr = f"try_cast(replace(replace({v}, '.', ''), ',', '.') AS DOUBLE)"
            continue
        if n_us_both and n_int + n_dot + n_us >= n and _all_match(
                con, stage, v, n, r"[+-]?(\d+|\d{1,3}(,\d{3})+)(\.\d+)?"):
            c.type, c.note = "DOUBLE", "decimal dot, comma as thousands separator"
            c.expr = f"try_cast(replace({v}, ',', '') AS DOUBLE)"
            continue
        _try_date(con, stage, c, v, n)

    # File-level evidence settles what one column alone cannot.
    def sure(c: Col, mark: str) -> bool:
        return bool(c.pending and c.pending.get("mark") == mark and not c.pending["ambiguous"])

    comma_file = any(sure(c, ",") or "decimal comma" in c.note for c in cols)
    dot_file = any(sure(c, ".") or "decimal dot" in c.note for c in cols)
    for c in cols:
        p = c.pending
        if p is None or "mark" not in p:
            continue
        v = p["v"]
        if p["mark"] == ".":
            if p["ambiguous"] and comma_file and not dot_file:
                c.note = "kept as text: the dot could be a thousands separator (other columns use a decimal comma)"
            else:
                c.type, c.expr = "DOUBLE", f"try_cast({v} AS DOUBLE)"
        else:
            if p["ambiguous"] and not comma_file:
                c.note = ("kept as text: the comma could be a decimal mark or a thousands separator"
                          if not dot_file else
                          "kept as text: the comma is probably a thousands separator (other columns use a decimal dot)")
            else:
                c.type, c.note = "DOUBLE", "decimal comma"
                c.expr = f"try_cast(replace({v}, ',', '.') AS DOUBLE)"
        c.pending = None

    families = {c.pending["family"] for c in cols if c.pending and c.pending.get("settled")}
    for c in cols:
        p = c.pending
        if p is None:
            continue
        c.pending = None
        if p.get("settled"):
            continue
        options = p["options"]  # {family: (format, has_time)}
        pick = [f for f in options if f in families]
        if len(pick) == 1:
            fmt, has_time = options[pick[0]]
            _set_date(c, p["v"], fmt, has_time)
            c.note += " (day/month order taken from another column of this file)"
        else:
            c.note = ("kept as text: day and month cannot be told apart ("
                      + " or ".join(fmt for fmt, _ in options.values()) + "); use strptime() yourself")


def _all_match(con, stage: str, v: str, n: int, pattern: str) -> bool:
    return con.execute(f"SELECT count(*) FILTER (regexp_full_match(v, ?)) FROM (SELECT {v} AS v FROM {stage})",
                       [pattern]).fetchone()[0] == n


def _set_date(c: Col, v: str, fmt: str, has_time: bool) -> None:
    c.type = "TIMESTAMP" if has_time else "DATE"
    c.expr = f"try_strptime({v}, '{fmt}')" + ("" if has_time else "::DATE")
    c.note = f"read with format {fmt}"


def _try_date(con, stage: str, c: Col, v: str, n: int, only: tuple[str, ...] | None = None) -> bool:
    formats = [f for f in _DATE_FORMATS if only is None or f[0] in only]
    sel = ", ".join(
        f"count(*) FILTER (year(try_strptime(v, '{fmt}')) BETWEEN 1900 AND 2100)" for fmt, _, _ in formats)
    counts = con.execute(f"SELECT {sel} FROM (SELECT {v} AS v FROM {stage})").fetchone()
    fits = [f for f, k in zip(formats, counts) if k == n]
    if not fits:
        return False
    options: dict[str, tuple[str, bool]] = {}
    for fmt, family, has_time in fits:
        options.setdefault(family, (fmt, has_time))
    if len(options) == 1:
        fmt, has_time = next(iter(options.values()))
        _set_date(c, v, fmt, has_time)
        c.pending = {"settled": True, "family": next(iter(options))}
    else:
        c.pending = {"options": options, "v": v}
    return True


# ---------------------------------------------------------------- loading


@dataclass
class TableInfo:
    name: str
    source: str
    sheet: str | None
    rows: int
    columns: list[dict]  # {name, type, original, note, nulls, distinct, examples}
    notes: list[str]
    sample: list[list[str]]
    status: str = "loaded"  # loaded | reloaded | unchanged | skipped
    files: list[str] = field(default_factory=list)  # workspace paths the table was built from
    skipped_files: list[str] = field(default_factory=list)  # matched but not readable as a table

    def to_json(self) -> str:
        return json.dumps({"columns": self.columns, "notes": self.notes, "sample": self.sample, "files": self.files})


def _fingerprint(customer: Customer, rels: list[str]) -> str:
    h = hashlib.sha256()
    for rel in rels:
        h.update(f"{rel}:{files.file_sha(customer, rel)}\n".encode())
    return h.hexdigest()


def _expand(customer: Customer, source: str) -> list[str]:
    if files.has_glob(source):
        rels = files.match_files(customer, source)
        if not rels:
            raise ToolError(f"no files match {source!r}")
        if len(rels) > MAX_GLOB_FILES:
            raise ToolError(f"{len(rels)} files match {source!r}; the limit is {MAX_GLOB_FILES}. Narrow the pattern.")
        return rels
    p = files.safe_path(customer, source)
    if p.is_dir():
        raise ToolError(f"{source!r} is a folder; give a file or a pattern such as {source.rstrip('/')}/*.csv")
    return [files.rel_of(files.root_of(customer), p)]


def _read_raw(path: Path, sheet: str | None, header_row: int | None) -> Raw:
    ext = path.suffix.lower()
    if ext in SHEET_EXT:
        return _read_sheet(path, sheet or sheet_names(path)[0], header_row)
    if ext == ".xls":
        raise ToolError("old .xls workbooks are not supported; only .xlsx")
    if ext in JSON_EXT or ext == ".parquet":
        con = duckdb.connect()
        try:
            fn = "read_parquet" if ext == ".parquet" else "read_json_auto"
            rel = con.execute(f"SELECT * FROM {fn}(?)", [str(path)])
            original = [d[0] for d in rel.description]
            rows = [tuple(_cell(v) if not isinstance(v, (dict, list)) else json.dumps(v, default=str) for v in r)
                    for r in rel.fetchall()]
        except duckdb.Error as e:
            raise ToolError(f"could not read {path.name} as a table: {str(e).splitlines()[0][:200]}") from e
        finally:
            con.close()
        return Raw(unique_names(original), original, rows, [], ext.lstrip("."))
    if ext in CSV_EXT or not ext:
        return _read_csv(path)
    raise ToolError(f"{path.name} is not a table file (csv, tsv, xlsx, json, parquet). "
                    "Use read_document for documents and images.")


def _base_name(source: str) -> str:
    name = source.rsplit("/", 1)[-1]
    stem = name.rsplit(".", 1)[0] if "." in name else name
    stem = re.sub(r"[*?\[\]]+", " ", stem)
    if not re.search(r"[0-9a-zA-Z]", stem):
        parents = [p for p in source.split("/")[:-1] if re.search(r"[0-9a-zA-Z]", re.sub(r"[*?\[\]]+", "", p))]
        stem = parents[-1] if parents else "table"
    return norm_name(stem, "table")


def _pick_name(con, wanted: str | None, source: str, sheet: str | None, suffix: str) -> str:
    taken = {r[0]: (r[1], r[2]) for r in con.execute(f"SELECT table_name, source, sheet FROM {META}").fetchall()}
    for name, owner in taken.items():
        if owner == (source, sheet) and wanted in (None, name):
            return name
    if wanted:
        name = norm_name(wanted, "table")
        if name in taken and taken[name] != (source, sheet):
            raise ToolError(f"table name {name!r} is already used for {taken[name][0]}; choose another")
        return name
    base = _base_name(source) + suffix
    parents = [norm_name(re.sub(r"[*?\[\]]+", "", p), "") for p in source.split("/")[:-1]]
    parents = [p for p in parents if p]
    candidates = [base] + ["_".join(parents[-k:] + [base]) for k in range(1, len(parents) + 1)]
    for cand in candidates:
        if cand not in taken and cand != META:
            return cand
    i = 2
    while f"{base}_{i}" in taken:
        i += 1
    return f"{base}_{i}"


def load(customer: Customer, source: str, *, sheet: str | None = None, table_name: str | None = None,
         header_row: int | None = None, force: bool = False) -> list[TableInfo]:
    """Load a file, a workbook (all sheets unless one is named) or a glob of files."""
    source = source.strip().replace("\\", "/").lstrip("/")
    rels = _expand(customer, source)
    root = files.root_of(customer)
    multi = files.has_glob(source)
    if not multi:
        source = rels[0]
    sheets: list[str | None] = [sheet]
    if not multi and sheet is None and (root / rels[0]).suffix.lower() in SHEET_EXT:
        names = sheet_names(root / rels[0])
        if len(names) > 1:
            if table_name:
                raise ToolError(f"this workbook has {len(names)} sheets ({', '.join(names)}); "
                                "name one with `sheet` when you set `table_name`")
            sheets = list(names)
        else:
            sheets = [names[0]]
    fingerprint = _fingerprint(customer, rels)
    out: list[TableInfo] = []
    with _connect(customer.id) as con:
        for sh in sheets:
            suffix = f"__{norm_name(sh, 'sheet')}" if len(sheets) > 1 else ""
            name = _pick_name(con, table_name, source, sh, suffix)
            options = {"header_row": header_row}
            prev = con.execute(f"SELECT fingerprint, options, info, row_count FROM {META} WHERE table_name = ?",
                               [name]).fetchone()
            if prev and not force and prev[0] == fingerprint and json.loads(prev[1]) == options:
                d = json.loads(prev[2])
                out.append(TableInfo(name, source, sh, prev[3], d["columns"], d["notes"], d["sample"], "unchanged",
                                     d.get("files") or rels))
                continue
            try:
                info = _build(con, root, name, source, sh, rels, multi, header_row)
            except ToolError as e:
                if len(sheets) > 1:  # an empty sheet must not block the others
                    out.append(TableInfo(name, source, sh, 0, [], [f"not loaded: {e}"], [], "skipped"))
                    continue
                raise
            info.status = "reloaded" if prev else "loaded"
            info.files = [rel for rel in rels if rel not in info.skipped_files]
            con.execute(f"INSERT OR REPLACE INTO {META} VALUES (?, ?, ?, ?, now()::TIMESTAMP, ?, ?, ?)",
                        [name, source, sh, fingerprint, info.rows, info.to_json(), json.dumps(options)])
            out.append(info)
    return out


def _build(con, root: Path, name: str, source: str, sheet: str | None, rels: list[str], multi: bool,
           header_row: int | None) -> TableInfo:
    notes: list[str] = []
    raws: list[tuple[str, Raw]] = []
    skipped: list[str] = []
    for rel in rels:
        try:
            raws.append((rel, _read_raw(root / rel, sheet, header_row)))
        except ToolError as e:
            if not multi:
                raise
            skipped.append(f"{rel} ({e})")
    if not raws:
        raise ToolError(f"none of the {len(rels)} matching files could be read as a table: {'; '.join(skipped[:3])}")
    if skipped:
        notes.append(f"{len(skipped)} file(s) skipped: " + "; ".join(skipped[:5]))

    # Union by column name, in first-seen order.
    columns: list[str] = []
    original: dict[str, str] = {}
    for _, raw in raws:
        for cname, orig in zip(raw.columns, raw.original):
            if cname not in original:
                columns.append(cname)
                original[cname] = orig
    file_col = None
    if multi:
        file_col = "source_file" if "source_file" not in original else "source_file_path"
        layouts = {tuple(raw.columns) for _, raw in raws}
        if len(layouts) > 1:
            notes.append(f"the {len(raws)} files have {len(layouts)} different column layouts; "
                         "columns are matched by name and missing ones are NULL")
    stage = "_ws_stage"
    con.execute(f"DROP TABLE IF EXISTS {stage}")
    all_cols = columns + ([file_col] if file_col else [])
    con.execute(f"CREATE TEMP TABLE {stage} ({', '.join(q(c) + ' VARCHAR' for c in all_cols)})")
    for rel, raw in raws:
        idx = {c: i for i, c in enumerate(raw.columns)}
        rows = [[(r[idx[c]] if c in idx and idx[c] < len(r) else None) for c in columns]
                + ([rel] if file_col else []) for r in raw.rows]
        rows = [[None if v is None else str(v) for v in r] for r in rows]
        if rows:
            con.executemany(f"INSERT INTO {stage} VALUES ({', '.join('?' * len(all_cols))})", rows)
    first = raws[0][1]
    if first.dialect:
        notes.append(first.dialect if not multi else f"{len(raws)} file(s), first one: {first.dialect}")
    notes += first.notes

    cols = [Col(c, original[c]) for c in columns]
    _infer(con, stage, cols)
    select = [f"{c.expr} AS {q(c.name)}" for c in cols] + ([q(file_col)] if file_col else [])
    con.execute(f"CREATE OR REPLACE TABLE {q(name)} AS SELECT {', '.join(select)} FROM {stage}")
    con.execute(f"DROP TABLE {stage}")
    if file_col:
        cols.append(Col(file_col, "", note="which file the row came from"))

    n = con.execute(f"SELECT count(*) FROM {q(name)}").fetchone()[0]
    described = []
    for c in cols:
        nulls, distinct = con.execute(
            f"SELECT count(*) - count({q(c.name)}), count(DISTINCT {q(c.name)}) FROM {q(name)}").fetchone()
        ex = [_fmt(r[0], 40) for r in con.execute(
            f"SELECT DISTINCT {q(c.name)} FROM {q(name)} WHERE {q(c.name)} IS NOT NULL LIMIT 3").fetchall()]
        d = {"name": c.name, "type": c.type if c.note != "which file the row came from" else "VARCHAR",
             "nulls": nulls, "distinct": distinct, "examples": ex}
        if c.original and c.original != c.name:
            d["original"] = c.original
        if c.note:
            d["note"] = c.note
        described.append(d)
    sample = [[_fmt(v, 40) for v in r] for r in con.execute(f"SELECT * FROM {q(name)} LIMIT 3").fetchall()]
    info = TableInfo(name, source, sheet, n, described, notes, sample)
    info.skipped_files = [x.split(" (", 1)[0] for x in skipped]
    return info


# ---------------------------------------------------------------- staying fresh


def refresh(customer: Customer) -> list[str]:
    """Reload every table whose source files changed. Returns one line per event."""
    return refresh_tables(customer)[0]


def refresh_tables(customer: Customer) -> tuple[list[str], list[TableInfo]]:
    """Like refresh(), and also returns the tables that were reloaded."""
    if not db_path(customer.id).exists():
        return [], []
    with _connect(customer.id) as con:
        metas = con.execute(f"SELECT table_name, source, sheet, fingerprint, options FROM {META}").fetchall()
    notes: list[str] = []
    reloaded: list[TableInfo] = []
    for name, source, sheet, fingerprint, options in metas:
        if source.startswith(DERIVED_PREFIX):
            continue  # written by the knowledge layer, not loaded from a file
        try:
            current = _fingerprint(customer, _expand(customer, source))
        except ToolError:
            notes.append(f"{name}: source {source} is gone; the table holds the last loaded state")
            continue
        if current == fingerprint:
            continue
        try:
            reloaded += load(customer, source, sheet=sheet, table_name=name,
                             header_row=json.loads(options).get("header_row"), force=True)
            notes.append(f"{name}: reloaded, {source} changed")
        except ToolError as e:
            notes.append(f"{name}: {source} changed but could not be reloaded ({e})")
    return notes, reloaded


# Portable normalisers every query can use (knowledge layer and detectors, D-032):
# nk() makes identifiers comparable across exports, num() reads numbers in any locale, dt() reads common date forms.
MACROS = [
    """CREATE OR REPLACE MACRO nk(x) AS NULLIF(regexp_replace(regexp_replace(lower(CAST(x AS VARCHAR)),
       '[^a-z0-9]', '', 'g'), '^0+([0-9])', '\\1'), '')""",
    """CREATE OR REPLACE MACRO num(x) AS TRY_CAST(CASE
       WHEN regexp_full_match(regexp_replace(CAST(x AS VARCHAR), '[^0-9,.-]', '', 'g'), '-?[0-9]{1,3}(\\.[0-9]{3})+(,[0-9]+)?')
         THEN replace(replace(regexp_replace(CAST(x AS VARCHAR), '[^0-9,.-]', '', 'g'), '.', ''), ',', '.')
       WHEN regexp_replace(CAST(x AS VARCHAR), '[^0-9,.-]', '', 'g') LIKE '%,%'
            AND regexp_replace(CAST(x AS VARCHAR), '[^0-9,.-]', '', 'g') NOT LIKE '%.%'
            AND NOT regexp_full_match(regexp_replace(CAST(x AS VARCHAR), '[^0-9,.-]', '', 'g'), '-?[0-9]{1,3}(,[0-9]{3})+')
         THEN replace(regexp_replace(CAST(x AS VARCHAR), '[^0-9,.-]', '', 'g'), ',', '.')
       ELSE replace(regexp_replace(CAST(x AS VARCHAR), '[^0-9,.-]', '', 'g'), ',', '') END AS DOUBLE)""",
    """CREATE OR REPLACE MACRO dt(x) AS COALESCE(TRY_CAST(x AS DATE), try_strptime(CAST(x AS VARCHAR),
       ['%d.%m.%Y', '%d/%m/%Y', '%Y%m%d', '%d-%m-%Y', '%d %b %Y', '%d %B %Y', '%b %d, %Y', '%Y/%m/%d'])::DATE)""",
]


def ensure_macros(customer_id: str) -> None:
    with _connect(customer_id) as con:
        for m in MACROS:
            con.execute(m)


def execute(customer_id: str, sql: str, *, fetch: bool = False, params: list | None = None) -> list[tuple] | None:
    """Run one statement with write access (code only: views, macros; never agent SQL)."""
    with _connect(customer_id) as con:
        for m in MACROS:
            con.execute(m)
        cur = con.execute(sql, params or [])
        return cur.fetchall() if fetch else None


def fetch_dicts(customer_id: str, sql: str, max_rows: int = 5000) -> list[dict]:
    """Rows as dicts, for code (detectors). Macros are available."""
    with _connect(customer_id) as con:
        for m in MACROS:
            con.execute(m)
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r, strict=True)) for r in cur.fetchmany(max_rows)]


def has_table(customer_id: str, name: str) -> bool:
    if not db_path(customer_id).exists():
        return False
    with _connect(customer_id) as con:
        return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [name]).fetchone()[0])


DERIVED_PREFIX = "knowledge:"


def write_derived(customer_id: str, name: str, columns: list[str], rows: list[tuple], *, source: str, note: str) -> int:
    """Replace a table written by the knowledge layer (all VARCHAR). It shows in list_tables like any table."""
    cols = unique_names(columns)
    with _connect(customer_id) as con:
        con.execute(f"DROP TABLE IF EXISTS {q(name)}")
        con.execute(f"CREATE TABLE {q(name)} (" + ", ".join(f"{q(c)} VARCHAR" for c in cols) + ")")
        if rows:
            con.executemany(f"INSERT INTO {q(name)} VALUES (" + ", ".join("?" for _ in cols) + ")",
                            [tuple(None if v is None else str(v) for v in r) for r in rows])
        sample = [list(r) for r in rows[:3]]
        info = json.dumps({"columns": [{"name": c, "type": "VARCHAR"} for c in cols], "notes": [note],
                           "sample": [[None if v is None else str(v) for v in r] for r in sample], "files": []})
        con.execute(f"DELETE FROM {META} WHERE table_name = ?", [name])
        con.execute(f"INSERT INTO {META} VALUES (?, ?, NULL, '', now(), ?, ?, '{{}}')",
                    [name, f"{DERIVED_PREFIX}{source}", len(rows), info])
    return len(rows)


def list_tables(customer: Customer) -> list[TableInfo]:
    if not db_path(customer.id).exists():
        return []
    with _connect(customer.id) as con:
        rows = con.execute(f"SELECT table_name, source, sheet, row_count, info FROM {META} ORDER BY table_name").fetchall()
    out = []
    for name, source, sheet, n, info in rows:
        d = json.loads(info)
        out.append(TableInfo(name, source, sheet, n, d["columns"], d["notes"], d["sample"], "loaded",
                             d.get("files") or []))
    return out


# ---------------------------------------------------------------- querying


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[tuple]
    total: int | None  # None when unknown
    truncated: bool


def query(customer: Customer, sql: str, max_rows: int = 50) -> QueryResult:
    sql = sql.strip().rstrip(";").strip()
    if not sql:
        raise ToolError("empty query")
    if not db_path(customer.id).exists():
        raise ToolError("no tables are loaded yet; use load_table first")
    with _connect(customer.id, read_only=True) as con:
        try:
            statements = con.extract_statements(sql)
        except duckdb.Error as e:
            raise ToolError(_sql_error(e)) from e
        if len(statements) != 1:
            raise ToolError("one statement per call")
        timer = threading.Timer(QUERY_TIMEOUT_SECONDS, con.interrupt)
        timer.start()
        try:
            cur = con.execute(sql)
            if cur.description is None:
                return QueryResult([], [], 0, False)
            columns = [d[0] for d in cur.description]
            rows = cur.fetchmany(max_rows + 1)
            truncated = len(rows) > max_rows
            total = None
            if truncated:
                rows = rows[:max_rows]
                try:
                    total = con.execute(f"SELECT count(*) FROM ({sql})").fetchone()[0]
                except duckdb.Error:
                    total = None
            else:
                total = len(rows)
            return QueryResult(columns, rows, total, truncated)
        except duckdb.InterruptException as e:
            raise ToolError(f"query stopped after {QUERY_TIMEOUT_SECONDS}s; make it cheaper") from e
        except duckdb.Error as e:
            raise ToolError(_sql_error(e)) from e
        finally:
            timer.cancel()


def _sql_error(e: Exception) -> str:
    msg = str(e).strip()
    if "read-only" in msg or "Cannot execute statement of type" in msg:
        return "tables are read-only here: only SELECT-style queries (WITH, DESCRIBE, SUMMARIZE included)"
    if "file system operations are disabled" in msg or "Permission Error" in msg:
        return "queries cannot read files directly; load a file with load_table and query the table"
    return "SQL error: " + msg[:900]


def _fmt(v: object, width: int = 200) -> str:
    if v is None:
        return "NULL"
    if isinstance(v, float):
        s = f"{v:.12g}"
    elif isinstance(v, datetime):
        s = v.isoformat(sep=" ")
    else:
        s = str(v)
    s = s.replace("\n", " ").replace("|", "/")
    return s if len(s) <= width else s[: width - 1] + "…"


def render(result: QueryResult, max_chars: int = 9000) -> str:
    if not result.columns:
        return "(no result)"
    lines = [" | ".join(result.columns)]
    used = len(lines[0])
    shown = 0
    for r in result.rows:
        line = " | ".join(_fmt(v) for v in r)
        if used + len(line) > max_chars:
            break
        lines.append(line)
        used += len(line) + 1
        shown += 1
    total = result.total
    if shown < len(result.rows) or result.truncated:
        of = f" of {total}" if total is not None else ""
        lines.append(f"[showing {shown}{of} rows; aggregate, filter or select fewer columns to see the rest]")
    else:
        lines.append(f"({shown} row{'s' if shown != 1 else ''})")
    return "\n".join(lines)
