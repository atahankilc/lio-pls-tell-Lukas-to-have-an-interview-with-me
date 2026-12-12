# Project state

_Last updated: Sat 12 Dec 2026, 23:05 CET. Update this file whenever the state changes._

## Phase

**4. The company runs on real data; making it better and showing it.** All modules are
built, tested (202 tests) and pushed to GitHub (`main`). The user decided to keep going overnight. API runs on :8000 with the clock on.
Spend so far (OpenAI): about USD 11 by the company (turns table) plus about USD 7 in
benchmark runs (separate databases, not in the turns table; C's reports).

## Now (Sat 12 Dec, 22:35 CET): read this first

- **The live company is paused (22:19).** OpenAI has answered every call with 429 "account not active, check
  billing details" since 22:10; there is no Anthropic key, and the user does not want one ("anthropic'i boşver").
  To resume: fix the OpenAI billing, then run `POST /api/runtime/resume` on :8000 (the API is up, pid in
  `lsof -ti :8000`). The user is moving on to the demo video.
- Main session, 19:05–22:35 (D-056 follow-ups, D-058 to D-066; all pushed, last 08b6f24):
  - Money is counted only when the supplier's own evidence shows it coming back (D-060). The plan shows cases by
    state, not "gains". Ten cases closed on our own notice were reopened. Late orders now carry their stock-out
    exposure. Recovered so far: none.
  - Goods already shipped are watched, not chased (D-061). Supplier and customer waits sleep until their date,
    their reply, or our follow-up time (D-062, D-066). The idle guard no longer overrides a chosen date. This was
    not yet measured live when the provider failed.
  - Hand-steered cases are tagged `founder-hint` in Langfuse and counted apart (D-063). The team leaves no more
    case hints: causes become general rules.
  - A refused claim goes to the decider at once. The decision must offer pursuing the money (D-065). #22: the
    decider chose to pursue, the escalation went to Boise's billing and contracts, and they forwarded it.
  - The company learns (D-064): every customer-person mail is read for standing instructions, and an hourly
    experience digest writes behaviour patterns per supplier or person, quote-checked. 37 patterns for 5 suppliers
    and 4 people. They come first in the case briefing (the length cap used to cut them).
  - Experiment `app/evals/experience_ab.py`, draft mode, 12 open cases with patterns hidden vs shown:
    pointless asks 4/11 → 2/9, fits 64 % → 78 %, no pair worse. Small sample. Rerun on all 34 open cases
    at 23:00 (provider back): hidden 3/30 mails pointless (10 %), shown 2/28 (7 %); fits 90 % → 93 %; pairs 2 better,
    1 worse; USD 3.18. No clear effect at scale: the baseline is already low, so the 12-case result is not claimed.
  - The 3D world (UI session): post office, rulebooks with learned patterns, vault, ships, jury lamp,
    data-room reader, and a timeline in place of Replay.
- The web UI was reorganised (22:00–23:05, UI session fc21a6, pushed through d715e36). See "What is live",
  World UI:
  - Two screens, switched at the top centre: **Map** and **Cases**. The left dock and the Mail panel are gone.
    The top-right figures (agents, open cases, at stake, spent) are gone too.
  - On the map, cards fold to their tabs:
    - Top left, "Now | Jury": what runs out first, objectives, the case funnel, scorecard tiles; the judges as
      gauges against the bar.
    - Top right, "For you | Learned from you": what waits for you case by case; the learned rules with the
      person's own words.
    - Recenter sits next to the switch; Working and Stop/Start sit in the timeline.
  - Cases screen, no 3D: the list (search, Your move / Open / Closed / All) on the left, the case's flow chart
    in the middle at full height (`ui/FlowChart.tsx`), and a right column with "Your move", "The case" and
    the step picked in the chart.
    - The vertical list view was tried and removed: the user wants the flow chart; it explains the system.
    - "Your move" was only checked with a fake item in the browser (nothing waited for a person). Look again
      once the company runs and a decision or held mail comes in.
- State at 22:16: 34 open cases (28 waiting on suppliers, mostly dates on Mon 14 Dec; 6 on people at the customer),
  40 closed (23 by the agents alone, 2 after a hint).
- Uncommitted in the tree, not the main session's: the "Langfuse vizyonumuzun gerçekleşme durumu" session (overseer
  experiment verdicts, role playbooks, D-067) and UI-session web files. They commit their own.

## Now (Sat 12 Dec, 18:40 CET): earlier

- Main session, 16:20–18:40 (D-045 to D-050, D-056; all live, pushed through 9009186):
  - Pace (D-045): an agent's next look at a case is at most 30 min ahead (`CASE_MAX_WAIT_MINUTES`); the overseer
    reviews hourly. Fixed: the overseer clock counted unread reports as pending wakes and never woke; a detector
    reopened cases the owner had closed with a corrected amount (now compares with its own last amount).
  - Honest closes (D-047): case types v4, outcomes the supplier must deliver (`expedited`, `split`, `negotiated`,
    `renewed`, ...) close only on the supplier's evidence; 8 cases closed as "expedited" on our own request (both
    answering suppliers had refused) were reopened. "Do nothing" closes as `no_action` (D-048).
  - Value scorecard (D-049, `docs/value-scorecard.md`): `GET /api/runtime/scorecard` and a panel under the company
    plan; seven measures beyond money (warning lead time, detection precision, time to resolution, supplier
    responsiveness, outcomes with proof, buyer effort per case with model spend, disruption avoided). Baselines and
    the line-stop cost must come from Acme (Q-054); the plan's money line now reads "at stake in resolved cases".
  - Pending decisions (D-050): a case does not wake before its request is due; once due the card says follow up,
    then re-route; a replaced request is retired only after the new one exists.
  - Decider load (D-056): the Head of Procurement had 73 % of requests (policy-correct: PP-07 §6 sends every action
    without a rule to her as an exception). Now standing instructions are learned from deciders' replies (quoted,
    checked in code, `guidance` claims per person, merged to at most 8), `who_decides` shows them with the person's
    load, the charter asks deciders only for what commits the customer, and batching urgency follows the case's need
    date. Backfill: 98 instructions from 86 replies, merged to 8 (Head of Procurement) and 7 (senior buyer).
  - Measure next (about 19:30): her share of requests (73 %), requests per hour to her (13–16), requests per case (1.7).
- Funnel at 18:40: 73 cases, 41 closed (10 duplicate, 5 invalid, 9 no_action, 6 contract price enforced, 2 claimed,
  2 rescheduled, 2 partly done, 1 each held, charged back, lapse and rebid, accepted risk, planning change); 99
  decision requests, 84 decided, 8 pending, median 5 min to a decision. No supplier-confirmed outcome and no
  negotiation saving yet. Spend USD 27 (turns).

- Human in the loop is live (D-054, D-055; Lio's feedback): mail that passed every check waits for a person by
  intent (info_request, question, commitment, offers; `decision_request` was set to send by the user), edited, sent
  or stopped in the case sheet with a reason; each verdict scores Langfuse (`human_review`,
  `checker_agrees_with_human`), lands in the `mail_check` gold set as a human label, and a real correction becomes a
  `guidance` rule all agents and checker-v6 follow. Decision requests still go by mail (`DECISION_CHANNEL=mail`, user:
  "şimdilik"); pending ones show in the panel and can be decided there. "Stop asking me" grants per case, supplier,
  person, agent or customer; "For you" panel lists what waits by case, the policy table, grants and lessons.
  Watch: drafts piling up while nobody approves (cases do not move on held mail), first lessons, checker-v6 on live
  mail (not calibrated; v6 adds `follows_buyer_rules`).
- D-057 (live 18:55): a new grant releases the held drafts it covers at once (each re-checked; a refusal stays held),
  and inside a granted scope a decision request asks nobody: the agent's recommendation is recorded as decided
  (`approvals.channel='auto'`, `decided_by='grant:<id>'`, "Decided itself" on the case). Price offers always wait
  (`mail_drafts.offer`, added by ALTER). Decision cards offer the same "stop asking me" scopes. No grants given yet.
- Fixed from live data (e5a9b94): the user approved three held chasers ("confirm A or B") seconds after deciding the
  same requests in the panel, so they went out. Deciding a request now withdraws held drafts on its thread or to its
  decider on the case. Checker fail rate rose to ~60 % after 18:23 because a learned D-056 rule read "route supplier
  mail through Felix"; the other session reworded learned ownership rules (54ee666). Watch that the rate drops.
- Live API restarted 19:00 CET with HEAD 54ee666 (main session); env now also `OVERSEER_REVIEW_HOURS=1
  CASE_MAX_WAIT_MINUTES=30 DECISION_CHANNEL=mail`; log `live-api.log` in the main session's scratchpad. If the old
  process hangs on shutdown (open UI connections), stop it with kill -9 after 15 s. New columns were
  added to `company_v2` by hand (see the D-054 schema note in `docs/architecture.md`).

- Live company: DB `company_v2`, API on :8000 started by the main session with
  `MAIL_PROVIDER=resend MAIL_DAILY_CAP=100000 MAIL_PROVIDER_DAILY_QUOTA=1500 MAIL_DRY_RUN=0 MAIL_REQUIRE_APPROVAL=0
  EVAL_INTERVAL_SECONDS=0`, log in the session scratchpad. Restart = `POST /api/runtime/pause`, wait until
  `busy` is empty, stop uvicorn, start it again with the same env, `POST /api/runtime/resume`. Schema changes
  need a manual `ALTER` (no migrations); the test DB `company_test` is reset by dropping the schema.
- D-044 (decision options name their resolution) worked once old decisions were flagged (D-045 card hint): 17
  outcome-shaped requests went out in the first 5 minutes after the restart.
- Shortage Radar live (D-043, detectors v6): 5 stock-out cases opened; Nora closed 2 as invalid (projection
  past the released plan), which led to the plan-horizon wording.
- Overseer (D-037/D-041): 4 case owners hired (sup-0019, 0010, 0011, 0029). Reviews hourly since D-045; its
  first review (16:40) ran an experiment (junior tier for Nora: 93 % cheaper, one incomplete mail, kept as is). Note: owner prompts are now re-synced from the template on every startup, so an
  overseer experiment on an owner's prompt would be overwritten by a restart (Q to settle if it happens).
- Calibration (D-042): checker-v5 held-out TPR 0.835 / TNR 0.879 on faithful items, not calibrated (7 real
  bad mails, bar needs 20 on real labels); `finding_supported` v2 not calibrated. All labels are
  dev-review by Claude subagents (`gold-labeler`), say so when showing numbers. Next: pull new production
  checks into gold and label them blind.
- Stuck: case #7, decision request #14 waits on the Plant Manager (out of office to 21 Dec); the CPO as next route is
  absent too, so re-routing is blocked; who decides needs the org chart (Q-055).
- Open with the user: Q-053 (decisions in the panel or by mail), Q-054 (ask Acme for the two scorecard baselines;
  the mail is held on the user's word). H asks whether to recompute case amounts (exposure instead of order value) in four
  detectors (late/unconfirmed lines, incoterm/drawing mismatch, contract_expiring, price_above_reference);
  it changes numbers on live cases. `docs/pitch/business-case.md` quotes old numbers (recall 0.30); parked
  until product work is done, must not go out as is. F (Nordholz portability) on hold.
- Sessions: H (Langfuse views, workstream I: Shortage Radar and Negotiator), W (world UI, pushed through
  facbf8c), G (detectors) report in their briefs under `docs/workstreams/`.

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
- World UI (http://localhost:5173) has two screens, switched at the top centre:
  - **Map**: the 3D company with speech bubbles, the news bar and the timeline (with the run switch); folding
    cards "Now | Jury" at top left and "For you | Learned from you" at top right; an agent opens in a left
    panel.
  - **Cases**: the case list, the case as a sequence chart (one row per actor, step cards linked to Langfuse
    traces), and a right column with your move, the case summary and the picked step. `?case=<id>` opens a
    case directly; old `?story=` links still work.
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
