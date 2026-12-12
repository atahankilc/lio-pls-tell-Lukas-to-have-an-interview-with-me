# Workstream G: detectors for the checks still missing

Read first: `CLAUDE.md`, `docs/architecture.md` ("Detectors and workers: step 3"),
`docs/architecture.md` ("Shortage Radar and Negotiator: step 6", D-043),
`backend/app/detect/detectors.py`, `backend/app/detect/seeds/detectors.json` (17 detectors),
`backend/app/detect/seeds/entities.json` (version 2),
`backend/app/runtime/seeds/case_types.json`, `backend/tests/detect/`.

**Do not open `docs/acme/private/`.** It holds the answer key the detectors are scored against; a
detector written from it is a bug (hard rule 2).

## Goal

Generic checks a procurement team runs, where the customer's data supports them:

1. **Notice obligation not met**: a contract or a supplier notice requires a notice, acknowledgement or
   document by a date, and no matching record exists by then (look for the document types intake
   knows, `doc_*` tables, and what the contract clauses demand).
2. **Supplier status conflict**: a supplier's release or approval status in the customer's data (master
   data, directives, release documents) contradicts what the supplier's own documents claim, or a
   conditional release has run out while orders are open.
3. **Stale tracker**: a working file the team maintains (a tracker, a list with dates) whose entries are
   past their dates without update, compared with what the ERP or documents say now.
4. **Failed lot still usable**: an inspection rejected a lot, and the stock or later movements show it
   unrestricted or consumed. (`failed_lot_in_stock` exists; check why it finds nothing and fix it
   generically if the data supports it.)
5. Check why `cancelled_but_received` and `stock_below_safety` find nothing on the live data: correct
   result or a mapping gap? Report which.

**Detectors read only `cv_*` views and `doc_*` tables** (architecture, "Detectors: a registry of
checks"). A detector that names a customer's raw table breaks hard rule 2. Items 2 and 3 likely need
data that has no canonical form yet (e.g. a supplier release or qualification status is not a column
of the `supplier` entity). If an item needs that, do not
write the detector: put in your report the proposed entity or column (name, type, help text, which
kinds of source tables would map onto it) and the detector SQL you would write once it exists. The
main session adds entities and re-runs the mapping.

**New since this brief was first written (D-043, workstream I):** entities `product` (weekly_units,
std_cost), `production_plan`, `bom` and `inbound_shipment` (shipment, eta, supplier, part, quantity, mode,
order_refs, etd, status, updated_at; export and tracker as one `UNION ALL`) exist and are mapped on the
live data (`cv_*` views). `stockout_projection` reads them; do not duplicate it. For item 3 (stale
tracker) use `cv_inbound_shipment`: e.g. a shipment whose ETA is past while its status is not
`arrived`/`delivered`, and no receipt for its `order_refs`, or sources that disagree on ETA or status
(the step 6 contract names that disagreement as a later finding). Check first whether the view keeps
the per-source rows you need or only the winning row; if it keeps only the winner, propose the change
instead of reading raw tables. Set `detectors.json` to version 7 (the main checkout is moving it to 6). Add your detectors at the end of
the list and do not edit existing ones, so your change merges cleanly.

Inspect data on a **copy** of the customer's table database: `fetch_dicts` opens the file for writing
(it re-creates macros) and would collide with the running API. Copy
`data/workspace-db/acme.duckdb` into your scratchpad, then from `backend/`:
`WORKSPACE_DB_DIR=<scratch dir> DATABASE_URL=postgresql+psycopg://company:company@localhost:5433/company_v2 uv run python -c "from app.workspace import tables; print(tables.fetch_dicts('acme', 'SELECT ...'))"`.
(`DATABASE_URL` is only read, for mapping status. Re-copy if you need fresher data.)

## Paths you own

`backend/app/detect/seeds/detectors.json` (bump `version`, two-space indent) and `backend/tests/detect/`
(synthetic fixtures only, invented names). Reuse case types; if one is missing, write the proposed type
in your report instead of adding it. Never write to a database, never call port 8000, never seed
`company_v2`, do not commit. Report per detector: findings on live data, amount per currency, what a
typical finding is (no raw rows), what you skipped and why. Then, separately: proposed case
types and proposed entities or columns, each with the detector it would enable.
