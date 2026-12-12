# Workstream G: detectors for the checks still missing

Read first: `CLAUDE.md`, `docs/architecture.md` ("Detectors and workers: step 3"),
`backend/app/detect/detectors.py`, `backend/app/detect/seeds/detectors.json` (16 detectors, D-036),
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

Inspect data read-only: from `backend/`,
`DATABASE_URL=postgresql+psycopg://company:company@localhost:5433/company_v2 uv run python -c "from app.workspace import tables; print(tables.fetch_dicts('acme', 'SELECT ...'))"`.

## Paths you own

`backend/app/detect/seeds/detectors.json` (bump `version`, two-space indent) and `backend/tests/detect/`
(synthetic fixtures only, invented names). Reuse case types; if one is missing, write the proposed type
in your report instead of adding it. Never write to a database, never call port 8000, never seed
`company_v2`, do not commit. Report per detector: findings on live data, amount per currency, what a
typical finding is (no raw rows), what you skipped and why.
