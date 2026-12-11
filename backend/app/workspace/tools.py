"""The agent's eyes and hands on a customer's files.

Generic on purpose: these tools know folders, checksums, tables and pages. What a
file is and what it means is for the agent to find out and remember.
"""
from __future__ import annotations

import asyncio
import re
from collections import Counter
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, Field

from app.core import events
from app.core.tools import ToolContext, ToolError, tool
from app.workspace import coverage, documents, files, places, sync, tables, watch

MAX_LIST = 150


def _size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / 1024 / 1024:.1f} MB"


def _ext(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    return name.rsplit(".", 1)[-1].lower() if "." in name else "(none)"


def go_to_subject(ctx: ToolContext, customer, path: str, activity: str) -> str:
    """Stand where the file belongs: at a supplier for its own folder, at the customer for
    its records, in the archive for patterns that span many places. Returns the place."""
    location = coverage.subject_place(customer, path)
    if location.startswith("supplier:") and not ctx.dry_run and not places.already_discovered(location):
        party = places.party_of(customer, path.strip().replace("\\", "/").lstrip("/"))
        payload = {"place": location, "kind": party.kind, "name": party.name}
        country = places.country_of(customer, party)
        if country:
            payload["country"] = country
        events.emit("place.discovered", agent_id=ctx.agent_id, customer_id=customer.id, **payload)
    ctx.set_state(location=location, activity=activity)
    return location


def _document_opened(ctx: ToolContext, customer, r, how: str, place: str) -> None:
    """Record the reading and tell the world. Nothing happens in a dry run."""
    if ctx.dry_run:
        return
    first = coverage.record_open(customer.id, r.path, r.sha256, how, ctx.agent_id) and not r.cached
    events.emit("document.read", agent_id=ctx.agent_id, customer_id=customer.id, path=r.path, kind=r.kind, place=place, pages=r.pages,
             via=r.via, cached=r.cached, first=first)


def _tables_loaded(ctx: ToolContext, customer, infos) -> None:
    """Record the files behind loaded tables; announce tables that were built or rebuilt."""
    if ctx.dry_run:
        return
    for t in infos:
        if t.status == "skipped":
            continue
        for path in t.files:
            try:
                coverage.record_open(customer.id, path, files.file_sha(customer, path), "table", ctx.agent_id)
            except ToolError:
                continue
        if t.status in ("loaded", "reloaded"):
            events.emit("table.loaded", agent_id=ctx.agent_id, customer_id=customer.id, table=t.name, rows=t.rows, files=len(t.files),
                     source=t.source, sheet=t.sheet, place=coverage.subject_place(customer, t.source),
                     reloaded=t.status == "reloaded")


# ---------------------------------------------------------------- sync


class SyncArgs(BaseModel):
    force: bool = Field(default=False, description="Sync even if one ran in the last two minutes. Rarely needed.")


@tool("sync_workspace", "Fetch the customer's current files from its portal (only what changed, by checksum) and "
      "report what was added, changed or removed. The customer's data changes several times a day without notice; "
      "sync before work that must be current. Loaded tables refresh themselves afterwards.", SyncArgs, mutating=True)
async def sync_workspace(ctx: ToolContext, args: SyncArgs) -> str:
    customer = files.customer_for(ctx)
    ctx.set_state(location="archive", activity="Syncing the customer's files")
    r = await sync.sync_customer(customer.id, force=args.force, agent_id=ctx.agent_id)
    if r.fresh:
        watch.notify(r, exclude=ctx.agent_id)
    head = f"{r.total} files in the workspace ({r.source})."
    if not r.fresh:
        head = f"Already synced {round(datetime.now(UTC).timestamp() - r.at)}s ago. " + head
    if not (r.added or r.changed or r.removed):
        return head + " Nothing changed." + (f" {len(r.failed)} download(s) failed." if r.failed else "")
    lines = [head + f" {len(r.added)} added, {len(r.changed)} changed, {len(r.removed)} removed."]
    for label, items in (("+", r.added), ("~", r.changed), ("-", r.removed)):
        lines += [f"{label} {p}" for p in items[:40]]
        if len(items) > 40:
            lines.append(f"{label} ... and {len(items) - 40} more (see changed_files)")
    if r.failed:
        lines.append(f"{len(r.failed)} download(s) failed and will be retried next sync: {', '.join(r.failed[:5])}")
    return "\n".join(lines)


# ---------------------------------------------------------------- discovery


class ListFilesArgs(BaseModel):
    folder: str = Field(default="", description="Folder inside the workspace, e.g. 'some/folder'. Empty = the top.")
    pattern: str = Field(default="", description="Optional glob on the file name, e.g. '*.pdf' or '*2026*'. "
                                                  "With a slash it is matched against the whole path.")
    recursive: bool = Field(default=False, description="List every file below the folder instead of one level.")


@tool("list_files", "See what files the customer has. Without arguments it shows the top-level folders with file "
      "counts; go into a folder to see its files with sizes and types. Start here when you do not know the data.",
      ListFilesArgs)
async def list_files(ctx: ToolContext, args: ListFilesArgs) -> str:
    customer = files.customer_for(ctx)
    ctx.set_state(location="archive", activity=f"Looking through {args.folder or 'the customer files'}")
    folder = args.folder.strip().replace("\\", "/").strip("/")
    if folder:
        p = files.safe_path(customer, folder)
        if p.is_file():
            st = p.stat()
            return f"{folder} is a file: {_size(st.st_size)}, type {_ext(folder)}"
    await asyncio.to_thread(files.scan, customer)
    rows = {f.path: f for f in files.known_files(customer.id)}
    paths = files.filter_paths(list(rows), folder, args.pattern)
    if not paths:
        return f"no files{' matching ' + repr(args.pattern) if args.pattern else ''} under {folder or 'the workspace'}"
    prefix = folder + "/" if folder else ""
    total = sum(rows[p].bytes for p in paths)
    head = f"{folder or '(workspace top)'}: {len(paths)} files, {_size(total)}"
    lines = [head]
    if args.recursive or args.pattern:
        shown = paths[:MAX_LIST]
        lines += [f"{p}  {_size(rows[p].bytes)}" for p in shown]
    else:
        direct = [p for p in paths if "/" not in p[len(prefix):]]
        sub: dict[str, list[str]] = {}
        for p in paths:
            rest = p[len(prefix):]
            if "/" in rest:
                sub.setdefault(rest.split("/", 1)[0], []).append(p)
        for name, members in sorted(sub.items()):
            kinds = Counter(_ext(m) for m in members)
            kinds_s = ", ".join(f"{n} {k}" for k, n in kinds.most_common(4))
            lines.append(f"{prefix}{name}/  {len(members)} files ({kinds_s}), {_size(sum(rows[m].bytes for m in members))}")
        shown = direct[:MAX_LIST]
        lines += [f"{p}  {_size(rows[p].bytes)}" for p in shown]
        paths = direct
    if len(paths) > len(shown):
        kinds = Counter(_ext(p) for p in paths)
        lines.append(f"[{len(paths) - len(shown)} more not shown; types here: "
                     + ", ".join(f"{n} {k}" for k, n in kinds.most_common(6)) + ". Narrow with folder or pattern]")
    return "\n".join(lines)


class ChangedFilesArgs(BaseModel):
    since: str = Field(default="24h", description="How far back: a duration like '90m', '6h', '2d', or an ISO "
                                                  "timestamp like '2026-01-31T08:00:00+01:00'.")


def parse_since(value: str) -> datetime:
    value = value.strip()
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(m|min|h|d|w)", value.lower())
    if m:
        unit = {"m": "minutes", "min": "minutes", "h": "hours", "d": "days", "w": "weeks"}[m.group(2)]
        return datetime.now(UTC) - timedelta(**{unit: float(m.group(1))})
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as e:
        raise ToolError(f"cannot read {value!r}; use '6h', '2d' or an ISO timestamp") from e
    return dt if dt.tzinfo else dt.astimezone()


@tool("changed_files", "Files that were added, changed or removed since a point in time, according to the checksums "
      "recorded at each sync. Use it to see what is new after a sync instead of re-reading everything.",
      ChangedFilesArgs)
async def changed_files(ctx: ToolContext, args: ChangedFilesArgs) -> str:
    customer = files.customer_for(ctx)
    ctx.set_state(location="archive", activity="Checking which files changed")
    since = parse_since(args.since)
    await asyncio.to_thread(files.scan, customer)
    rows = files.changed_since(customer.id, since)
    stamp = since.astimezone().strftime("%Y-%m-%d %H:%M")
    if not rows:
        return f"nothing changed since {stamp}"
    lines = [f"{len(rows)} file(s) changed since {stamp} (+ new, ~ content changed, - removed):"]
    for r in rows[:MAX_LIST]:
        mark = "-" if r.removed_at else ("+" if r.first_seen >= since else "~")
        lines.append(f"{mark} {r.path}  {_size(r.bytes)}  {r.last_changed.astimezone().strftime('%m-%d %H:%M')}")
    if len(rows) > MAX_LIST:
        lines.append(f"[{len(rows) - MAX_LIST} more not shown; use a later `since`]")
    return "\n".join(lines)


# ---------------------------------------------------------------- tables


class LoadTableArgs(BaseModel):
    path: str = Field(description="A CSV, TSV, XLSX, JSON or Parquet file in the workspace. A glob such as "
                                  "'folder/*/name.csv' loads all matching files into one table with a "
                                  "source_file column.")
    sheet: str | None = Field(default=None, description="For a workbook: the sheet to load. Default: every sheet, "
                                                         "each as its own table.")
    table_name: str | None = Field(default=None, description="Name for the table. Default: derived from the file name.")
    header_row: int | None = Field(default=None, description="For a sheet: the row number holding the column "
                                                              "names, if the automatic guess was wrong.")


def _describe(t: tables.TableInfo, with_sample: bool = True) -> str:
    where = t.source + (f" [sheet {t.sheet}]" if t.sheet else "")
    if t.status == "skipped":
        return f"(sheet {t.sheet!r} of {t.source} {'; '.join(t.notes)})"
    lines = [f"table {t.name}: {t.rows} rows, from {where}" + (f" ({t.status})" if t.status != "loaded" else "")]
    lines += [f"  note: {n}" for n in t.notes]
    for c in t.columns:
        extra = []
        if c.get("original"):
            extra.append(f"header {c['original']!r}")
        if c.get("note"):
            extra.append(c["note"])
        stats = f"{c['distinct']} distinct" + (f", {c['nulls']} null" if c["nulls"] else "")
        eg = ", ".join(c["examples"])
        lines.append(f"  {c['name']} {c['type']} | {stats} | e.g. {eg}" + (f" | {'; '.join(extra)}" if extra else ""))
    if with_sample and t.sample and len(t.columns) > 1:
        lines.append("  first rows:")
        lines += ["    " + " | ".join(r) for r in t.sample[:2]]
    return "\n".join(lines)


@tool("load_table", "Make a tabular file queryable with SQL. Detects delimiter, encoding, decimal mark and date "
      "format, and reports the table name, every column with its type, distinct count and example values. Types "
      "are conservative: identifiers with leading zeros stay text, and anything ambiguous stays text with a note. "
      "Column names are lower-cased with underscores. Loading the same file again is free; a changed file "
      "reloads itself.", LoadTableArgs)
async def load_table(ctx: ToolContext, args: LoadTableArgs) -> str:
    customer = files.customer_for(ctx)
    go_to_subject(ctx, customer, args.path, f"Loading {args.path}")
    infos = await asyncio.to_thread(tables.load, customer, args.path, sheet=args.sheet,
                                    table_name=args.table_name, header_row=args.header_row)
    await asyncio.to_thread(_tables_loaded, ctx, customer, infos)
    out = "\n\n".join(_describe(t, with_sample=len(infos) == 1) for t in infos)
    return out if len(out) <= 11000 else out[:11000] + "\n[cut; use describe_tables with a table name for the rest]"


class SqlArgs(BaseModel):
    query: str = Field(description="One read-only SQL statement (DuckDB dialect) over the loaded tables.")
    max_rows: int = Field(default=50, ge=1, le=500, description="Rows to return. Aggregate instead of raising this.")


@tool("sql", "Run a read-only SQL query (DuckDB dialect) over the tables you loaded with load_table. Join across "
      "files here; keys may need normalising first (cast, trim, lpad, regexp_extract), so check the column types "
      "and examples. The result is capped; aggregate or filter rather than reading whole tables.", SqlArgs)
async def sql(ctx: ToolContext, args: SqlArgs) -> str:
    customer = files.customer_for(ctx)
    ctx.set_state(location="archive", activity="Querying the customer's tables")
    notes, reloaded = await asyncio.to_thread(tables.refresh_tables, customer)
    await asyncio.to_thread(_tables_loaded, ctx, customer, reloaded)
    try:
        result = await asyncio.to_thread(tables.query, customer, args.query, args.max_rows)
    except ToolError as e:
        if "does not exist" in str(e):
            names = [t.name for t in await asyncio.to_thread(tables.list_tables, customer)]
            raise ToolError(f"{e}\nLoaded tables: {', '.join(names) or 'none yet (use load_table)'}") from e
        raise
    out = tables.render(result)
    if notes:
        out = "[" + "; ".join(notes) + "]\n" + out
    return out


class DescribeTablesArgs(BaseModel):
    table: str | None = Field(default=None, description="A table name for full column details. Default: an "
                                                         "overview of all loaded tables.")


@tool("describe_tables", "List the tables that are loaded, with their source file, row count and columns. Give a "
      "table name for the full detail (types, distinct counts, examples, notes).", DescribeTablesArgs)
async def describe_tables(ctx: ToolContext, args: DescribeTablesArgs) -> str:
    customer = files.customer_for(ctx)
    ctx.set_state(location="archive", activity="Checking which tables are loaded")
    notes, reloaded = await asyncio.to_thread(tables.refresh_tables, customer)
    await asyncio.to_thread(_tables_loaded, ctx, customer, reloaded)
    infos = await asyncio.to_thread(tables.list_tables, customer)
    if not infos:
        return "no tables loaded yet; use list_files to find tabular files and load_table to load them"
    if args.table:
        match = [t for t in infos if t.name == args.table.strip().lower()]
        if not match:
            raise ToolError(f"no table {args.table!r}. Loaded: {', '.join(t.name for t in infos)}")
        return _describe(match[0])
    lines = [f"[{'; '.join(notes)}]"] if notes else []
    for t in infos:
        where = t.source + (f" [sheet {t.sheet}]" if t.sheet else "")
        cols = ", ".join(f"{c['name']} {c['type']}" for c in t.columns)
        lines.append(f"{t.name} ({t.rows} rows, {where}): {cols}")
    out = "\n".join(lines)
    return out if len(out) <= 11000 else out[:11000] + "\n[cut; ask for one table by name]"


# ---------------------------------------------------------------- documents


class ReadDocumentArgs(BaseModel):
    path: str = Field(description="A file in the workspace: PDF, image/scan, Word, spreadsheet, or any text file.")
    question: str | None = Field(default=None, description="Ask this instead of getting the full text. The answer "
                                                           "quotes the passages it rests on. Cheaper to read for "
                                                           "long documents.")
    pages: str | None = Field(default=None, description="For PDFs: pages to read, e.g. '1-3,7'. Default: all.")
    vision: bool = Field(default=False, description="Read the pages from their image even if they have a text "
                                                    "layer. Use when stamps, signatures or handwriting matter.")
    tier: str | None = Field(default=None, description="Model strength for scans and questions: junior, mid "
                                                       "(default) or senior. Use senior only for hard handwriting.")


@tool("read_document", "Read a document. PDFs with text come back as text; scans and photos are transcribed by a "
      "vision model, including handwriting, stamps, strike-throughs and footnotes, in the original language with "
      "an English gloss. With a `question` you get an answer with quotes instead of the whole text. The result is "
      "a faithful reading, not a judgement: deciding what it means is yours. Each document is read once and then "
      "served from cache.", ReadDocumentArgs)
async def read_document(ctx: ToolContext, args: ReadDocumentArgs) -> str:
    customer = files.customer_for(ctx)
    place = go_to_subject(ctx, customer, args.path, f"Reading {args.path.rsplit('/', 1)[-1]}")
    r = await documents.read(customer, args.path, question=args.question, pages=args.pages, vision=args.vision,
                             tier=args.tier, agent_id=ctx.agent_id)
    await asyncio.to_thread(_document_opened, ctx, customer, r, "read", place)
    return documents.wrap(r)


class ExtractFieldsArgs(BaseModel):
    path: str = Field(description="A document in the workspace.")
    schema_description: str = Field(description="What you want out of it, in your own words: the records and the "
                                                "fields of each. For example the items, their prices and units, "
                                                "validity dates and the conditions for changing them.")
    json_schema: dict | None = Field(default=None, description="Optional: an exact JSON Schema for the result. "
                                                               "Without it you get records with values and the "
                                                               "quotes they come from.")
    pages: str | None = Field(default=None, description="For PDFs: pages to use, e.g. '2-5'. Default: all.")
    tier: str | None = Field(default=None, description="junior, mid (default) or senior.")


@tool("extract_fields", "Pull structured data out of a document as JSON: you describe the fields, a model fills "
      "them from the document only, with the supporting quote and page for each value and a list of what it could "
      "not find. Use it when you need values to compare or compute with, rather than prose. Cached per document "
      "and description.", ExtractFieldsArgs)
async def extract_fields(ctx: ToolContext, args: ExtractFieldsArgs) -> str:
    customer = files.customer_for(ctx)
    place = go_to_subject(ctx, customer, args.path, f"Extracting data from {args.path.rsplit('/', 1)[-1]}")
    r = await documents.extract(customer, args.path, args.schema_description, json_schema=args.json_schema,
                                pages=args.pages, tier=args.tier, agent_id=ctx.agent_id)
    await asyncio.to_thread(_document_opened, ctx, customer, r, "extract", place)
    return documents.wrap(r, max_chars=11000)
