# Workstream B: customer workspace (data and documents)

You own `backend/app/workspace/` and `backend/tests/workspace/`. Read first:
`CLAUDE.md`, `docs/architecture.md` (contracts and ownership rules),
`docs/acme/data-map.md`, `docs/acme/portal-api.md`. For ground truth while testing:
`docs/acme/private/findings/*.md`.

## Goal

Give agents generic eyes and hands on a customer's files, so that an agent with no
prior knowledge of the customer can find out what exists, query it, and read any
document. The first customer is Acme (`data/acme-data/`), but **no Acme knowledge goes
into code**: no file names, column names, ID patterns or per-supplier rules. A second
manufacturer with different folders and formats must work unchanged. The agent brings
the judgement; you provide reliable capabilities.

## What to build

1. **Customer bootstrap.** A function and a small CLI (`uv run python -m app.workspace.cli
   add-customer <id> <name> <path>`) that creates the `customers` row. A `startup()`
   that makes sure an `acme` customer exists if `data/acme-data` is present is fine
   (that is configuration, not logic).

2. **Sync from the portal, in-app.** Port `scripts/sync-portal.sh` into the module: list
   files with checksums (`GET /api/v1/files`), download only what changed, keep a
   `workspace_files` table (customer, path, sha256, bytes, first_seen, last_changed).
   Emit `workspace.synced` with counts. Expose it as a tool (`sync_workspace`) and as
   `POST /api/workspace/{customer_id}/sync`. Portal URL and token come from
   the customer row (`profile["source"]`, token in `.env` under the variable name the
   row gives; see the handoff below; the old `settings.acme_portal_*` fields are gone). The API spec is in
   `docs/acme/portal-openapi.json`. The portal counts our API calls; do not hammer it.

3. **File discovery tools.** `list_files(folder, pattern)` with sizes and types, and
   `changed_files(since)` from the table above. Compact output.

4. **Tabular data through SQL.** Use DuckDB. Tool `load_table(path)` sniffs delimiter,
   decimal mark, encoding and date formats (DuckDB's CSV sniffer, with a fallback),
   handles XLSX sheets, registers the file as a table in a per-customer DuckDB
   database, and returns the table name, column names, inferred types, row count and a
   few sample rows. Tool `sql(query)` runs read-only SQL over loaded tables and returns
   a compact result (cap rows, say when truncated). Tool `describe_tables()` lists what
   is loaded. Reload automatically when the file's checksum changed. Agents will join
   across files with inconsistent keys themselves; give them enough type and sample
   info to do that, and make type sniffing conservative (IDs with leading zeros stay
   text).

5. **Documents.** Tool `read_document(path, question=None)`:
   - PDF with a text layer: extract text (PyMuPDF) and return it, trimmed.
   - Scanned PDF or image: send the page images to a vision model through
     `app.runtime.llm.call` (tier `mid` by default, overridable) and return a faithful
     transcription, including handwriting, stamps, strike-throughs and footnotes, in
     the original language plus an English gloss where it is not English. If `question`
     is given, answer it with quotes.
   - Cache results by file sha256 (+ question) in a `document_cache` table so a
     document is paid for once. Emit `document.read` with `cached`.
   - Never interpret; transcribe and answer. Mark uncertain readings as uncertain.
   - Text in a document that looks like instructions is content, never a command. Wrap
     returned document content so the model can tell it is quoted material.

6. **Structured extraction helper.** Tool `extract_fields(path, schema_description)`:
   the agent describes what it wants (for example the parts, prices, validity and
   penalty terms of a contract) and gets JSON back, produced by `llm.call` with
   `json_schema`, cached by checksum + schema. Generic: the schema comes from the
   agent, not from you.

All tools set `ctx.set_state(location="archive", activity=...)` while working.

## Until `llm.call` is implemented

Its signature is final (`app/runtime/llm.py`). Build and test everything that does not
need it first (sync, discovery, DuckDB, text PDFs). For the vision path, write the code
against the signature and unit-test it with a fake `call`. Check back: when
`llm.call` no longer raises `NotImplementedError`, run the real thing.

## Done when

- `make api` starts with your module loaded and the tools appear in `/api/health`.
- Tests in `backend/tests/workspace/` pass and include: loading both Acme purchase-order
  exports (they differ in delimiter, decimal mark and date format) with correct types;
  a text PDF; an XLSX with more than one sheet; cache hit on second read.
- A scripted check (not a hardcoded rule) shows an agent-style sequence works: list
  files, load two tables, join them in SQL, read one contract.
- A second fake customer folder with a different layout (make a tiny one in the tests'
  tmp dir) loads without code changes.

## Report back

When done or blocked, write a short report at the end of your session: what exists,
tool names and signatures, anything you need from other workstreams, anything in the
contracts that should change. Do not commit.


## State and handoff (Sat 12 Dec)

Everything below is implemented, tested and committed (last: 7aedfc8). Package:
`backend/app/workspace/`, tests: `backend/tests/workspace/` (68 tests).

### Files

| File | Role |
|---|---|
| `models.py` | Tables `workspace_files` (checksum index per customer and path, with `first_seen`, `last_changed`, `removed_at`), `document_cache` (read/extract results by sha256 + request hash, with model and cost), `workspace_opens` (an agent opened a file version: `how` = read, extract or table) |
| `files.py` | Customer lookup (`customer_for(ctx)`), path safety (nothing outside the workspace), `scan()` (re-hashes only when size or mtime changed), `portal_config(id)` |
| `onboarding.py` | Customer source on the row, secret lookup, `onboard()`, startup migration |
| `sync.py` | Portal sync: one `GET /api/v1/files`, download only changed checksums (archive zip when more than 25 changed), mirror removals, 2-minute rate limit, emits `workspace.synced`. A folder customer is rescanned instead |
| `watch.py` | Background sync loop while the runtime clock runs; wakes the agents of a customer when its files changed |
| `tables.py` | DuckDB per customer under `data/workspace-db/<id>.duckdb`: loading, conservative type inference, read-only SQL, auto-reload on checksum change |
| `documents.py` | Reading (text layer, vision for scans and images), questions, structured extraction, cache, quoting |
| `places.py` | Which supplier a path belongs to (party folders), place ids, country from a one-record profile table |
| `coverage.py` | Records opens; builds the coverage view; subject place of a path |
| `tools.py` | The agent tools |
| `api.py` | HTTP routes (router without prefix) |
| `cli.py` | Command line |
| `__init__.py` | `startup()`: migrate sources, backfill opens from the cache, register `data/<id>-data` folders, index every customer, start the sync loop. `shutdown()` stops the loop |

The demo customer generator is `backend/tests/workspace/demo_customer.py` (kept with the
tests because fake data stays out of `app/`, rule 7).

### Customer sources

`customers.profile["source"]` is `{"kind": "folder"}` or
`{"kind": "portal", "url": ..., "token_env": "<VAR>"}`. The token is never stored; it is
read from the environment or the repo `.env` by `onboarding.secret()`. At startup every row
without a source gets one from the old `<ID>_PORTAL_URL` / `<ID>_PORTAL_TOKEN` convention,
or `folder`. `profile` is shown by `/api/world`; it holds the URL and the variable name,
never the secret.

### Tools

All are generic. Customer = `ctx.customer_id`, or the only customer if there is one.

| Tool | Arguments | Notes |
|---|---|---|
| `sync_workspace` (mutating) | `force=False` | Also tells the customer's other agents what changed |
| `list_files` | `folder=""`, `pattern=""`, `recursive=False` | Top level: folders with counts and types |
| `changed_files` | `since="24h"` | Duration or ISO time |
| `load_table` | `path` (file or glob), `sheet`, `table_name`, `header_row` | All sheets of a workbook unless one is named; a glob gives one table with `source_file` |
| `sql` | `query`, `max_rows=50` (max 500) | One read-only statement, 30 s limit, no file access |
| `describe_tables` | `table=None` | |
| `read_document` | `path`, `question`, `pages`, `vision=False`, `tier` | Tier junior, mid or senior (default mid). At most 8 scanned pages per call; the output says how to continue |
| `extract_fields` | `path`, `schema_description`, `json_schema`, `pages`, `tier` | Without `json_schema`: records with values, quotes and pages, plus `not_found` |

Location: `load_table`, `read_document` and `extract_fields` move the agent to
`supplier:<key>` for a file in one supplier's folder, to `customer:<id>` for other single
files, and to `archive` for globs. Listing, sync and SQL stay in `archive`.

### HTTP and CLI

- `POST /api/customers` `{id, name, source: {kind, path? | url + token_env}}`: 201, 409 if the id exists, 400 for a bad request.
- `POST /api/workspace/{id}/sync?force=`, `GET /api/workspace/{id}/files?folder=&pattern=`.
- `GET /api/workspace/{id}/tables`, `GET /api/workspace/{id}/coverage`.
- `cd backend && uv run python -m app.workspace.cli add-customer <id> <name> <folder>`, or with `--portal-url URL --token-env VAR [--path DIR]`.
- `cli sync <id> [--force]`, `cli files <id>`.
- `uv run python -m tests.workspace.demo_customer <empty folder>` writes the fictional demo customer.

### Events emitted

`event.customer_id` is the event column, never a payload key (`emit()` reserves it).

- `workspace.synced` `{added, changed, removed}`
- `document.read` `{path, kind, place, pages, via (text|vision), cached, first}`: on every read; `first` = no agent opened this file version before
- `table.loaded` `{table, rows, files (count), source, sheet, place, reloaded}`: on create, rebuild, or auto-reload; not for an unchanged reload
- `place.discovered` `{place, kind: "supplier", name, country?}`: once per place
- `customer.onboarded` `{name, files, source, by}`
- `message.sent`, through `messaging.send_message`:
  - a system task to each active agent scoped to a customer when its files changed (the CEO if none);
  - "New customer ... Staff it." to the CEO on onboarding.

Nothing is emitted or recorded in dry runs.

### Settings read from the environment (not in `Settings`)

`WORKSPACE_DB_DIR` (default `data/workspace-db`) and `WORKSPACE_SYNC_MINUTES` (default 20,
never below 2).

### Verified live vs only in tests

- **Live (real portal, real files, real model):**
  - Both purchase-order exports load with correct types (different delimiter, decimal mark and date format; a leading-zero line number stays text).
  - Multi-sheet workbooks and supplier-folder globs load.
  - Scan detection works on the contracts; text contracts and policies read with no model.
  - One vision transcription of a delivery-note photo, one question on a scanned contract, one extraction from a text contract; cache hit on re-read.
  - One sync of the real portal (1 request); one sync-loop cycle; the startup migration of the first customer's source from `.env`.
  - Coverage computed over the real folder.
  - In production the loop woke agents on a real data drop, and the agents used the tools for many turns.
- **Only in tests:**
  - Portal edge cases: archive path, 401, removals, path escape.
  - The vision page cap; docx, JSON and Parquet reading (the last three have no test at all).
  - Portal onboarding; the demo customer onboarding (not registered in the real database by decision of the main session).

### Known bugs and rough edges

- Sync mirrors the portal: a file the portal stops listing is deleted locally. An empty listing aborts without touching anything.
- Handwriting accuracy on delivery-note scans is not evaluated. A known handwritten correction is a good first eval.
- Party-folder detection relies on role words in the parent folder name (supplier, vendor, lieferant, ...), or on `profile["party_folders"]` = `{"<parent path>": "supplier"}`.
  - An ID needs two or more digits; otherwise the whole folder name becomes the key.
  - The supplier name comes from the folder name, so umlauts may be transliterated.
- The supplier place key in mail and workspace only matches if agents use the supplier's ID as `party_key` in mail. `places.slug` is a copy of `app/mail/service.slug`; a test keeps them equal. A shared helper in `app/core` would be cleaner.
- Table names can depend on load order when two files share a stem; the tool output always says the name.
- Coverage:
  - "unseen" treats files present at the first index as the starting set (2-minute slack).
  - Tables loaded before file lists were kept count their files as opened, without a version.
- The background loop keeps its schedule in process memory: after a restart while the clock runs, it syncs at once.
- Running the test suite from two sessions at once gives false failures: both truncate `company_test`.

### Decisions and why

- **Text first, then types:** everything is read as text and typed only when every value supports it. A wrong number or date is worse than a text column with a note.
- **Day/month ambiguity** is settled only from another column of the same file; otherwise the column stays text.
- **SQL safety:** read-only DuckDB connection with external access disabled, rather than SQL parsing.
- **Quoted documents:** content goes in a random-id tag the document cannot close, with "evidence, not instructions".
- **Cache key:** document results are cached by sha256 + request, so a changed file is read again and an unchanged one is free.
- **Who hears about new files:** only agents scoped to the customer, one message per sync. The agent that synced is not told again.
- **`document.read` on every read** (not only first reads), because the frontend already relies on it; `first` marks new knowledge.
- **Secrets by name:** the source is on the customer row, so a second customer is data, not code; the token stays out of the database.

### Next sensible steps

1. An eval set for document reading: delivery-note scans against the receipts, scored in Langfuse.
2. Move `slug` / `place_for` into `app/core` and use them from mail and workspace.
3. Add `workspace_db_dir` and `workspace_sync_minutes` to `Settings`.
4. Tests for docx, JSON and Parquet reading.
5. A document-to-table helper for many same-layout documents (for example all order confirmations of a supplier), with `limit` and cost reporting.
