# Project state

_Last updated: Sat 12 Dec 2026, 00:45. Update this file whenever the state changes._

## Phase

**4. The company runs on real data; making it better and showing it.** All modules are
built, tested (202 tests) and pushed to GitHub (`main`). The user decided to keep going overnight. API runs on :8000 with the clock on.
Spend so far (OpenAI): about USD 11 by the company (turns table) plus about USD 7 in
benchmark runs (separate databases, not in the turns table; C's reports).

## What is live (when the API runs)

- Team hired by the CEO: Ada (ceo, senior), Mira (contract-analyst, mid), Lea
  (procurement-liaison, junior), Tess (supply and sourcing analyst, mid; hired after the
  founder widened the mandate to the whole account).
- 5 objectives for Acme (supply continuity, contract renewal decision, overpayments,
  sourcing proposal on a supplier's price demand, repeat delivery failures), 10 open cases
  with money at stake, mail threads with four Acme people; drafts by mid/junior agents are
  reviewed by their manager (D-018).
- A real portal data drop (Fri 22:06) was synced automatically and led to new objectives
  and cases: proof on data not seen at kickoff.
- World UI (http://localhost:5173): grows with the company, suppliers appear when
  discovered, case pins, speech bubbles, narrator line, Now panel (objectives), data room
  and supplier buildings show how much has been read, "follow this case" story view with
  step cards linked to Langfuse traces, director camera.
- Langfuse: every turn traced, tool spans tagged with case ids, evaluator scores, draft
  review and CEO review scores on the judged traces; calibration queue
  `judge-calibration-v1` (21 items) waiting for human labels.
- Benchmark (developer-side, private answer set, 20 items): live analyst 6/20 then more
  after the price hint; isolated runs per config at about 5–9/20, precision 1.0. Run-to-run
  spread about ±3, so configs are not yet separated. Results in `docs/acme/private/eval/`.

## Lessons recorded today

- Prompt-level hints from the founder (the price hint) blur the "agents found it
  themselves" story; fix behaviour in code and charter, message the CEO only as a real
  founder would.
- Stale memories keep wrong rules alive; the charter now tells agents to forget superseded notes.
- Sessions in a different permission mode may hold cross-session messages; verify a
  session started work (file changes, busy state) before reporting it as running.

## Sessions

All parallel sessions (B, C, D, E) wrapped up and wrote "State and handoff (Sat 12 Dec)"
in their `docs/workstreams/*.md` brief; a fresh session continues from that brief plus
`docs/architecture.md`. The user is resetting them.

## Next

**Sat 12 Dec, after the first run: retrospective and redesign.** The first run produced no
outcomes (11 cases, 0 resolved, 0 decision requests). Findings with IDs:
`docs/acme/private/retro-2026-12-12.md` (local). Research-backed redesign, waiting for the
founder's decisions: `docs/design/foundations.md`. **Accepted by the founder (D-019 to D-027).**
Work follows foundations §10, step 1 first (operating model in code). A full DB dump of the first run is in
`data/db-archive/` (local). The founder asked: no hour estimates or deadline framing; plan as
if there were a week.

Earlier notes (before the retrospective):

**The user's direction (Sat 00:30): the app is far from done; improve the product before any
pitch, demo or customer-page work** (see the user's words in the session; pitch drafts in
`docs/pitch/` are parked). Ask the user what bothers them most in the app and work on that.

Known product gaps:
- Agents coordinate a lot (case stories are mostly internal messages); CEO cost dominates.
- Analyst coverage: benchmark at about 9 of 20 known issues for mid, never found some categories
  (cancelled but received, drawing revision, missing supplier notice, cutoffs); more steps helped junior.
  Next measurement: mid at 28 steps (n=2), then a CEO change with expected effect.
- Judges: calibration queue `judge-calibration-v1` waits for human labels.
- Second customer onboarding works (fictional demo data in `data/demo-customers/`, not registered).

## How to run

- `make db`, then `cd backend && MAIL_DRY_RUN=0 MAIL_REQUIRE_APPROVAL=1 uv run uvicorn app.main:app --port 8000`,
  `make web` (http://localhost:5173). The clock starts paused: resume in the UI (spends money).
