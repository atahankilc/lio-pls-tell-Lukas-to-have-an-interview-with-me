# Project state

_Last updated: Fri 11 Dec 2026, 21:40. Update this file whenever the state changes._

## Phase

**4. The company runs on real data; making it better and showing it.** All five modules
(runtime, workspace, mail, management, world) are built, tested (162 tests) and pushed to
GitHub (`main`, last pushed commit `8a95d1b`). The real company runs locally (API on
:8000, real `company` DB, clock on, OpenAI tiers).

## What is live

- Team, hired by the CEO from a one-paragraph founder brief: Ada (ceo, senior), Mira
  (contract-analyst, mid), Lea (procurement-liaison, junior).
- Cases opened by Mira from Acme data: a contract renewal deadline with large open orders
  after expiry, a goods receipt booked at ten times the corrected delivery note quantity,
  and a conditional late-delivery claim screen.
- **Not found yet:** prices paid above contract (the largest money in the data).
- Mail: 3 threads with Acme people (MV, RP, FB), replies in character within minutes.
  Drafts by mid/junior agents are approved by their manager (Ada did this live);
  senior agents send directly (D-018).
- Langfuse: every turn traced; 6 evaluators score in the background. Judge
  `finding_supported` scored real findings 0.0: likely miscalibrated.
- Spend about USD 2.60 (OpenAI), about 75% of it the CEO.

## Running now (parallel sessions, Fri 21:35)

| Session | Task |
|---|---|
| C management | Private ground-truth set of expected findings, `finding_recall` evaluator, benchmark runner, calibrate `finding_supported`. Ground truth never reaches agents. |
| D world | UI on the real backend by default; mail, drafts, cases and agent performance panels; Langfuse trace links. |
| B workspace | Background portal sync while the clock runs; wake agents with the changed files. |
| E mail | Idle, done. |
| main | Jury review of the build (subagent), context files. |

## Blocked on the user

- [ ] Anthropic key (not urgent; company runs on OpenAI).
- [ ] Ask a Lio mentor Q-044 (do the personas remember mail across threads; do the
  organisers weigh our mail).

## Next

1. Act on the jury review.
2. Langfuse "real improvement" story: benchmark shows the miss (prices above contract),
   a config change found by an experiment closes it, measured before/after.
3. Business model and pricing (vision: the sales agent owns it; at least a clear story).
4. Demo script and pitch video (Saturday).
5. Re-sync the portal; check the organisers' feed for data drops.

## How to run

- `make db`, then the API: `cd backend && MAIL_DRY_RUN=0 MAIL_REQUIRE_APPROVAL=1 uv run uvicorn app.main:app --port 8000`.
  The clock starts paused: `POST /api/runtime/resume` (spends money), `/pause`.
- UI: `make web`, open http://localhost:5173/?api=http://localhost:8000 (until D changes the default).
