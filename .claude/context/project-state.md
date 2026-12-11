# Project state

_Last updated: Fri 11 Dec 2026, 23:10. Update this file whenever the state changes._

## Phase

**4. The company runs on real data; making it better and showing it.** All modules are
built, tested (202 tests) and pushed to GitHub (`main`). Paused for the night: clock
paused, API stopped, computer off. Spend so far about USD 10.4 (OpenAI).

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

## Next (Saturday)

1. Restart: `make db`, then `cd backend && MAIL_DRY_RUN=0 MAIL_REQUIRE_APPROVAL=1 uv run uvicorn app.main:app --port 8000`,
   `make web`; resume the clock from the UI (spends money).
2. Proposed, not yet started (user to confirm): B customer onboarding flow + generic
   portal connector; D a customer-facing page (money found, decisions waiting, mail);
   main session demo script and video plan.
3. Langfuse story: finish the benchmark comparison (C), label the calibration queue,
   one measured CEO change (e.g. tier) with predicted vs observed.
4. Business case: `docs/pitch/business-case.md` is a draft; prices and framing are the user's call.
5. Ask a Lio mentor Q-044. Feature freeze Sat about 18:00, then video.
