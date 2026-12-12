# Project state

_Last updated: Sat 12 Dec 2026, 09:00. Update this file whenever the state changes._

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

**Sat 12 Dec, foundations step 1 (operating model in code) is built and running.** Contracts in
`docs/architecture.md` ("Operating model", "Knowledge layer: schema"), accepted as D-028. Built:
case-type registry with exit rules (`app/runtime/cases.py`, `seeds/case_types.json`), decision requests
that close by mail (`decisions.py`, `request_decision` / `record_decision`), autonomy by mail intent with
a clean-context checker (`autonomy.py`, `mail_checks`), due-case wakes and the idle/stall guard in the
scheduler, the new charter, the account-lead role template (`roles/account_lead.md`), outcome numbers
(`GET /api/runtime/outcomes`), knowledge schema and write rules (`app/knowledge/`). Tests: 232 green.

The step-1 run uses database `company_v2` (fresh company, only the mail history carried over) on :8000
with `MAIL_DRY_RUN=0 MAIL_REQUIRE_APPROVAL=0 EVAL_INTERVAL_SECONDS=0`; the old API was stopped on the
user's word. First measurements (00:21–00:45 UTC): 9 cases, 6 awaiting supplier with dated follow-ups,
12 supplier mails, 5 of 6 supplier threads answered, 0 internal messages, USD 0.72; 0 decision requests
went out because the checker saw only the case card (fixed in checker-v3: it now sees the case's other
threads). The mail provider caps new recipients (Q-050). Next: measure decision requests with checker-v3,
then step 2 (knowledge foundation).

Step-1 result with checker-v3 (00:21–01:05 UTC): 13 cases (9 awaiting supplier, 1 executing a decision,
3 evidenced), 0 closed, 0 stalled; 1 decision request sent, answered in 4.2 min and recorded (option A);
22 supplier mails, 9 of 10 supplier threads answered; checker refused 9 of 16 (some right, some strict on
"one clear ask"; to be measured on a labelled set in step 4, not loosened by eye); USD 1.23 for 20 turns.
Committed as 58f83bc (not pushed).

**Sat 12 Dec, foundations step 2 (knowledge foundation) built, D-030.** Contract in
`docs/architecture.md` ("Knowledge layer: step 2"). Ingestion reads every file once outside the agent
loop (junior model, quote check, `doc_<type>` SQL tables, background loop while the clock runs, USD cap per
batch); document-type registry (`app/knowledge/seeds/doc_types.json`); company model from the customer's
own org chart, policy and contacts (`who_decides`, `company_people`); claims with trust set from the
source replace `remember`/`recall`/`forget`/`kb_write` (`note`, `knowledge`); automatic replies become
availability claims and do not count as answers; the layered briefing (customer card + task context,
5,000 characters each) replaces the recency notes, and turns store `context_refs`; coverage endpoint
`GET /api/knowledge/{customer}/coverage`. Tests: 238 green. UI: Intake card (ingestion progress), "understood" counts indexed files, decision-request box shows who and when and has no approve/reject buttons (the customer decides by mail). `company_v2` was migrated by hand (two
columns added, the empty knowledge tables recreated). Run: full ingestion of the portal data, then the
company runs on it.

**Sat 12 Dec, foundations step 3 (detectors and workers) built, D-032.** Contract in
`docs/architecture.md` ("Detectors and workers: step 3"). `app/detect/`: canonical views `cv_<entity>`
mapped per customer by a model and checked in code (`mapping.py`, seed `entities.json`); detector registry
(`detectors.py`, seed `detectors.json`, 10 portable checks) that opens cases in stage `detected` for the
account lead, deduplicated by `cases.detector_key`, at most 15 new per run, only once intake has caught
up; `spawn_workers` (read-only, parallel, capped, quotes checked; `worker_runs`); intake loads every table
file; SQL macros `nk()`, `num()`, `dt()`; existing account leads follow the role template
(`roles.sync_account_leads`). UI: Intake ball (D-031), worker balls, detector narration. Tests: 251 green.
First live run: the mapping unified both order exports (913 lines, 99.7 % of receipts join); the first
detector run fired from the daily loop while intake was re-reading (gate added since, not yet live);
15 cases (8 price above master price, 4 short receipts, 1 delivery-note vs booking, 2 directives); the
account lead closed the 3 that duplicated its own cases with proof. Mail: the live company runs on Resend since
12 Dec 09:52 (user: "evet resend'e geç"): `MAIL_PROVIDER=resend`, inbox `procurement@team.atem-lab.com`
(registered in the portal), daily cap 80 sent+received; old AgentMail threads still poll and answer.
Detection gate for the daily loop is live with this restart.

**Sat 12 Dec, foundations step 4 (evals) built, D-033.** Contract in `docs/architecture.md`
("Evals: step 4"). `app/evals/`: four hard checks in code (`evidence_in_source`, `decision_respected`,
`mail_complete`, `recipient_allowed`) replace `evidence_cited` and the approval and email judges (retired,
kept for history); scores carry the evaluator version and reports use the current version only (score ids
per version); gold sets in `gold_items` with the label's source (`human` from run-1 draft decisions,
`dev-review` by Claude Code reading the sources, `mutation` made by code, `outcome` from what happened);
calibration per judge version (`judge_calibrations`, bar TPR and TNR 0.8 on 20+ per label, per-source
numbers, Langfuse experiment on dataset `gold-<judge>`); judges count only when calibrated; mail checker
split into `checker_input`/`judge_mail` and stores its input; benchmark recall by money, matches confirmed
in code, unreviewed new cases count as false; `benchmark detectors` scores detector cases per detector;
outcome funnel with daily snapshot (`outcome_snapshots`, Langfuse `outcomes` trace). Also today: intake
reads 6 files at once and is called Ida (Document Controller) in the world; `llm_calls` ledger counts
every model call (spend by kind on hover); our own 80-mail cap removed (Resend's quota guard stays);
detectors take turns for new cases (one noisy check cannot use the allowance). First detector score
against the key: recall 0.30, money-weighted 0.26; `confirmation_later_than_requested` opened 21 cases
with 1 key match, the first tuning target for step 5. Tests: 264 green.
First calibration (held-out half, dev-review labels by Claude Code subagents reading the sources, plus run-1
human decisions, mutations, outcomes): neither judge passes the bar, both are too strict. `finding_supported`
v1: catches 98% of bad cases, passes 57% of good ones (n 61/28). Mail checker checker-v3: catches 93% of bad
mails, passes 39% of good ones (n 135/71; on run-1 human approvals 1 of 11). So judge scores stay out of
reports, the checker keeps blocking (D-033), and tuning both on the dev half is the next eval step.
First tuning round done (D-034): checker-v4 passes 70% of good mails (was 41%) but catches fewer real bad
ones (repeat questions, stacked asks); finding_supported v2 passes 75% of good cases (was 57%). Still not
calibrated. Next: catch repeat questions again without blocking good follow-ups.
Then D-035: checker-v5 live (catches 68% of real bad mails, passes 47% of good), charter tells agents to ask
for a decision once a finding is evidenced and to accept a counterpart's date, late-confirmation detector now
compares with the planned date (4 findings, was 21). Outcome funnel at that point: 58 cases, 37 first
questions, 5 decision requests, 3 decided, 0 resolved. Next: new detectors for the 13 missed categories
(subagent working on cancelled-but-received, receipt without order, stock below safety, incoterm, drawing
revision, unclaimed late-delivery charges, contract expiry fix), then watch whether cases reach a resolution.
Done as D-036: recall 0.60, money-weighted 0.64; 8 new cases opened. Next: watch the funnel.
Step 5 built (D-037): overseer plus case owners per supplier (`app/overseer/`). Parallel briefs written for
other sessions: `docs/workstreams/F-portability.md` (Nordholz on its own DB and port), `G-detectors.md`
(remaining checks, no access to the key), `H-langfuse.md` (project views), `W-world-cast.md` (UI: show
workers, auditors, the mail desk, the jury and the overseer).
Caveat: case inputs show the case as it is now, not when it was written; mail inputs are cut at check time.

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
