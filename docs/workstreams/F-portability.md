# Workstream F: second customer as the portability test

Foundations §10 step 6, done early and in isolation. Read first: `CLAUDE.md`, `docs/architecture.md`
(knowledge layer, detectors and workers, evals), `docs/design/foundations.md` §10.

## Goal

Show that the product runs on a second manufacturer with no code written for it: the Nordholz demo
data in `data/demo-customers/nordholz/` (German folder names, other formats). Everything that breaks is
either a generic fix or a finding.

## How

- Own database and port, never the live company: create `company_nordholz` on the local Postgres
  (port 5433, same user as `company_v2`), run the API with
  `DATABASE_URL=...company_nordholz MAIL_DRY_RUN=1 MAIL_REQUIRE_APPROVAL=1 uv run uvicorn app.main:app --port 8001`.
  No mail leaves this instance. Do not touch `company_v2` or port 8000.
- Add the customer with the workspace CLI (`add-customer`) pointing at the local folder, let intake
  read it, let the mapping and the detectors run, open the cases.
- Record what happened: files read and failed, entities mapped and not, detectors run, skipped
  (missing `requires`) or erroring, cases opened, what the account lead did in its first turns.

## Paths you own

`backend/app/workspace/`, `backend/app/knowledge/`, `backend/app/detect/mapping.py`, their tests, and
`docs/portability.md` (your report). Fixes must be generic: no Nordholz file names, column names,
German words as constants or per-customer branches. If a fix needs a contract change (a new
entity field, a new table), stop and write it in the report instead.

Do not edit `backend/app/detect/seeds/`, `backend/app/runtime/`, `backend/app/core/`, `backend/app/evals/`
or `.claude/context/`. Do not commit. End with the report: what ran unchanged, what you fixed and why it is
generic, what still breaks.
