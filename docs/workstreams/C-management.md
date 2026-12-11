# Workstream C: management loop (Langfuse at the core)

You own `backend/app/management/` and `backend/tests/management/`. Read first:
`CLAUDE.md`, `.claude/context/vision.md` (the part on Langfuse as the management
layer is the heart of this workstream), `docs/architecture.md` (especially Runtime
interface and Langfuse conventions), `docs/challenge/langfuse-challenge.md`,
`.claude/context/providers.md`. Load the `langfuse` skill and follow it: fetch current
docs before writing code, read `references/setting-up-evals.md`,
`references/judge-calibration.md`, `references/cost-optimization.md`,
`references/create-dataset.md`.

## Goal

The CEO agent runs the company from evidence. It reads Langfuse to see what each
agent costs and how well it does its job, and acts: demote an agent to a cheaper tier
when quality holds, promote when it does not, rewrite a prompt, hire for a gap, fire,
and add or fix evals when the metrics do not measure the right thing. Each decision
is recorded with the numbers behind it, and its effect is checked afterwards. This is
also our entry for the Langfuse challenge ("fit to your problem", "real improvement"):
a before and after that came out of Langfuse data, produced by the system itself.

You build the **capabilities** (tools and jobs). The CEO's judgement is the LLM's; do
not script its decisions.

## What to build

1. **Langfuse access layer** (`langfuse_client.py`). Thin functions over the Langfuse
   SDK or public API (check the docs for the current way to query): traces for an
   agent in a time window (filter by `user_id` = agent id and by tags), observations,
   costs and token totals, scores by name, creating scores, datasets and dataset
   items, dataset runs (experiments). Keys from `settings.langfuse_*`. Everything
   degrades gracefully when keys are missing.

2. **Performance report** (`performance.py`). For an agent and optionally a config
   version: turns, cost (total and per turn), tokens, latency, tool error rate, eval
   scores (mean and n per score name), cases opened and resolved, money at stake in
   those cases (from the `cases` table). Comparison of two versions of the same agent
   with honest sample sizes. Company-wide table sorted by cost. Budget view per
   provider against the limits in `providers.md`.

3. **Evaluators.** A registry in the DB (`evaluators` table: name, kind `code` or
   `judge`, description, target role or agent, the judge prompt or the name of a code
   check, created_by, active). A runner that applies active evaluators to new traces
   and writes scores to Langfuse, on a schedule and on demand. Start with a small,
   useful set that is not customer-specific, for example:
   - code: turn finished without tool errors; output cites a source for every claim
     in a case's evidence; email body within length and without placeholders;
   - judge (through `app.runtime.llm.call`, cheap tier): is the finding supported by
     the quoted evidence; is the email to a supplier clear, polite, specific and does
     it ask for one concrete thing; did the agent respect the approval rule (never
     claims to approve).
   Emit `eval.created` and `eval.scored`.

4. **Datasets and experiments.** Build Langfuse datasets from real work: a finished
   turn (input context, expected properties) becomes a dataset item; failures found
   by evaluators are added as hard cases. `run_experiment(agent_id, candidate_changes,
   dataset)`: re-run the dataset items with a candidate config (for example a lower
   tier or a new prompt) **without changing the live agent**, score the runs, return
   the comparison. This is what lets the CEO say "junior does this as well for a
   fifth of the price" with numbers. It needs a way to run an agent turn against a
   candidate config; request that from the runtime as
   `app.runtime.agent.run_turn(agent_id, trigger, config_override=..., dry_run=True)`
   and code against it. Keep experiments small (a `limit`, default 10 items).

5. **CEO tools** (registered with `@tool`, used by the CEO agent and by an HR-like
   agent if the CEO hires one):
   - `team_performance(window_hours?)`, `agent_performance(agent_id, version?)`,
     `compare_versions(agent_id, v1, v2)`, `budget_status()`;
   - `list_team()`, `hire_agent(...)` (wraps `registry.hire_agent`; the CEO writes the
     full spec including system prompt, tier, tools, scope, appearance), `update_agent(
     agent_id, changes, reason)`, `fire_agent(agent_id, reason)`. Every one requires a
     `reason` that cites evidence, and goes through `registry` so versions and events
     are recorded;
   - `list_available_tools()` so the CEO knows what a new hire can be given;
   - `list_evaluators()`, `create_evaluator(...)`, `update_evaluator(...)`,
     `run_evaluators(agent_id?)`;
   - `run_experiment(...)` as above;
   - `record_review(subject_agent, verdict, metrics, decision)` which stores the
     review (`reviews` table) and emits `review.completed`. A later review of the same
     agent should show whether the last decision worked.
   Guard rails in code, not in the prompt: a cap on headcount (configurable, default
   8), a cool-down between changes to the same agent (so effects can be measured), no
   firing the last agent holding a role with open cases, and the CEO cannot change
   its own tier upwards.

6. **The CEO and the founding prompt.** `seed.py` creates the CEO if no agents exist:
   system prompt describing its job (run a company that does procurement work for
   manufacturers; start lean; hire when work demands it; review from evidence; mind
   the budget; never do the workers' work itself), its tools, a duty such as "review
   the company" every N minutes, `location="sky"`. The CEO must be able to start from
   an empty company and a new customer and hire the first workers itself. Do not seed
   workers.

7. **API.** `GET /api/management/performance`, `GET /api/management/reviews`,
   `GET /api/management/evaluators`, `GET /api/management/budget` for the UI.

## Dependencies and how to work before they land

- `registry` and `messaging` exist. `llm.call` and the agent loop are being written by
  the main session; signatures are in `docs/architecture.md`.
- There are no real traces yet. Build the Langfuse layer against the documented API,
  test with recorded or synthetic responses, and write a script that creates a handful
  of synthetic traces following our conventions (tagged `synthetic`, in a way that is
  easy to filter out and delete) to exercise the reports. Remove them before real runs.
- Langfuse keys: if `settings.langfuse_public_key` is empty, say so in your report and
  continue with fakes.

## Done when

- Tests pass for reports, evaluator runner, guard rails and tool wrappers (with fakes).
- Against the real Langfuse project (when keys exist): performance report returns real
  numbers, a score written by an evaluator is visible, a dataset and one experiment
  run exist.
- Starting the API with an empty database creates the CEO.

## Report back

Short report at the end: what exists, tool names and signatures, what you need from
the runtime, contract changes you propose, and the exact Langfuse fields and filters
you rely on (so the runtime sets them). Do not commit.

## State and handoff (Sat 12 Dec)

Written by the session that built workstream C, for whoever continues it. Read this, then
`docs/architecture.md`. Everything below is in `backend/app/management/` and
`backend/tests/management/`. Customer-specific details (ground truth, run results, judge verdicts on
real items) are only under `docs/acme/private/` (gitignored); nothing here names records.

### What exists

| Module | What it does |
|---|---|
| `langfuse_client.py` | Thin read/write layer over the Langfuse SDK v5: Observations v2 (cursor pages), Scores v3, Metrics v2, datasets, scores with stable ids. Groups observations into turns (root `agent-turn`; also rebuilds a turn whose root is outside the window). Degrades to "disabled" without keys. |
| `performance.py` | Per-agent and team reports, version comparison with small-n caveats, budget, snapshots. Union of the local `turns` table and Langfuse by trace id (Langfuse is the authority for cost, tokens, latency). **Only agents that exist in this database count**: traces from tests, benchmark copies or other databases in the same Langfuse project are ignored. Judgement scores and benchmark scores are left out of score averages. |
| `evaluators.py` | Registry (table `evaluators`, versioned) plus runner. Code checks `no_tool_errors`, `evidence_cited`, `email_well_formed`; LLM judges (junior tier) `finding_supported`, `email_quality`, `approval_rule_respected`. Scores 0..1 go to Langfuse on the turn trace and to the mirror table `evaluator_runs` (idempotent per evaluator version and turn). Reads tool calls from `turns.tool_call_log`, with Langfuse as fallback. `refresh_defaults()` moves unedited default judges to the current default prompt at startup. |
| `experiments.py` | Datasets `agent-turns/<agent>` from real turns (failures as hard cases), `run_experiment` with baseline and candidate config as dry-run replays, split dev/holdout by item hash, `items_used` with repeats flagged, `experiment.completed` event. Refuses any `benchmark/` dataset. |
| `changes.py`, table `change_attempts` | Memory of improvement attempts: every hire, update and fire with reason, `expected_effect`, optional metric, direction and `problem` label; predicted vs observed shown in `agent_performance`, `record_review` and `change_history`, also after a revert. |
| `guardrails.py` | In code, not in prompts: reason length, headcount, cooldown on measured fields (system_prompt, tier, model, effort, max_steps), no self-change, fire rules, `scope.mail_autonomy` only from above in the chain, `max_steps` 8 to 40. |
| `mailstats.py` | Effective mail autonomy and its source (tier default or explicit override), draft outcomes as author, decisions and wait times as reviewer. Shown in `agent_performance` under `mail`. |
| `judgements.py` | Human and manager judgements as Langfuse scores on the judged work: `ceo_review` (from `record_review`, which now needs `rating` good/mixed/poor) on the subject's recent turn traces; `draft_review` (1 approved, 0 rejected, comment = reviewer's note) on the author's turn trace, by a sweep in the evaluator loop. |
| `tools.py` | The CEO's tools: team_performance, agent_performance, compare_versions, budget_status, list_team, hire_agent, update_agent, fire_agent, list_available_tools, list_evaluators, create_evaluator, update_evaluator, run_evaluators, build_dataset, run_experiment, record_review, change_history. |
| `seed.py` | Seeds the CEO (prompt in `CEO_PROMPT`: hiring and trust, mail review and delegation, predict before changing, dev/holdout) and the default evaluators at startup. No workers. |
| `api.py` | `GET /api/management/` performance, performance/compare, reviews, evaluators, budget, changes, experiments. |
| `calibration.py` | Judge calibration against human labels (below). |
| `benchmark.py` | Developer-side ground-truth benchmark of the analyst role (below). |
| `synthetic.py` | Invented traces fenced by tag `synthetic` to test the Langfuse path; `create/report/evaluate/delete`. |

The evaluator loop (`__init__.py`) runs only while the company clock runs: draft sweep, then evaluators.

### Commands

```
uv run python -m app.management.synthetic create|report|evaluate|delete
uv run python -m app.management.calibration prepare [--cases 14 --emails 8]   # queue + judge verdicts (private file)
uv run python -m app.management.calibration agreement                         # after humans labelled
uv run python -m app.management.benchmark upload                              # private truth -> Langfuse datasets
uv run python -m app.management.benchmark live --agent <id>                   # score a real agent's cases (read only)
uv run python -m app.management.benchmark run --agent <id> [--tier T] [--prompt-file F] [--max-steps N] --label L
uv run python -m app.management.benchmark report [--labels ...]               # tables in docs/acme/private/eval/
```

`benchmark run` copies the agent's config, the customer row and the document cache into a fresh
database `<db>_bench_<stamp>_<pid>` and runs the role from scratch as normal turns (memory, knowledge
base, cases work as live), without mail tools or portal sync (MAIL_DRY_RUN=1 forced; the child refuses
any database without `_bench_`). The database is dropped at the end; runs can go in parallel. Document
readings are shared between runs through `data/benchmark/doc-cache.json`. The agent's cases are matched
against the private ground truth by one junior judge (`finding_recall`: recall, severity-weighted recall,
contract-scope recall, precision with supported-new / unsupported / duplicate labels).

### Langfuse objects

- Datasets: `agent-turns/<agent>` (experiments), `benchmark/acme-findings-v1` (private ground truth, 20 items, 7 marked uncertain), `benchmark/analyst-review-v1` (one task item; each benchmark run is a dataset run).
- Experiments: "analyst benchmark" runs labelled per config; "<agent> config test" from `run_experiment`.
- Annotation queue `judge-calibration-v1`: 21 real items (13 case states, 8 emails) as `calibration-subject` traces; BOOLEAN score configs `human_finding_supported`, `human_email_quality`. **Not labelled yet.** Click path: Langfuse project → Annotation Queues (left sidebar, under Evaluation) → `judge-calibration-v1` → Process queue → read the item (its metadata holds the rubric) → set the score true/false → Complete + next. Then run `calibration agreement`.
- Scores on turn traces: the six evaluators, `ceo_review`, `draft_review`. Benchmark scores (`finding_recall`, `finding_recall_weighted`, `finding_precision`, `run_cost_usd`) live only on benchmark experiment traces, with counts per category as comment.

### Verified live vs only in tests

Live (real Langfuse, real model): turn grouping, tags and metadata arrive; cost by model; scores
written and read back; a real judge call; dataset and experiment runs; the annotation queue; benchmark
`live` and `run` end to end; `draft_review` scores on real traces (all decided drafts); the fixed
`finding_supported` (v3) and `email_quality` (v2) in the live registry; the CEO row updated to the
current prompt (v3); fake rows of a non-existent agent removed from the real database.

Only in tests: `ceo_review` (no review recorded since the change), the mail-autonomy guard rail,
`max_steps` through `update_agent` (column now live, change not yet made), `refresh_defaults` at
startup on a fresh database. Test suite: `uv run pytest tests/management` (42 passing).

### Benchmark results so far (counts only)

Analyst role from scratch, up to 3 turns, 20 reference findings. Mean (min-max). Precision was 1.0
in every run.

| config | runs | found of 20 | cost $ | $ per found | step-limit hits |
|---|---|---|---|---|---|
| mid, current prompt | 2 | 9.0 (9-9) | 1.17 (0.95-1.39) | 0.13 | 1.0 |
| mid, generic-method prompt | 2 | 6.5 (6-7) | 0.68 (0.58-0.78) | 0.10 | 0.5 |
| junior, 28 steps | 2 | 6.0 (4-8) | 0.29 (0.11-0.47) | 0.04 | 0.5 |
| junior, current (16 steps) | 3 | 3.0 (1-5) | 0.11 (0.09-0.14) | 0.06 | 1.0 |

The live analyst's own cases scored 6 of 20 earlier, with precision 1.0. Categories no config found:
cancelled-but-received lines, drawing revision, missing supplier notice, supplier cutoff deadline.
Mid at 28 steps (two runs) was stopped unfinished at handoff: no result yet.

### Decisions and why

- **The benchmark is developer-side only.** The CEO sees nothing from it, not even the aggregate. A number the CEO could optimise against would leak the answers slowly and make the company tune to our exploration instead of the customer's data.
- **`finding_supported` judges the whole case**, meaning the current claim against all evidence so far, not each update in isolation. The per-write version failed nearly everything. The relaxed `email_quality` stopped failing "status and expected date" as two asks. It also no longer predicts reviewers' rejections, which are about routing and context the rubric cannot see; the draft approval rate is the better delegation metric.
- **Judgements are not measurements.** `ceo_review` and `draft_review` are shown on the traces but kept out of score averages, so the CEO cannot grade itself.
- **A Langfuse turn counts only if its agent exists in this database.** This stops test runs and benchmark copies from leaking into live reports and evaluators.
- **Mail autonomy follows tier by default.** Senior sends; mid and junior are reviewed. An override comes only from above in the chain.

### Known bugs and rough edges

- The benchmark's `--max-usd` cap is checked between turns, so one turn can overshoot. A cold document cache adds about $0.2 to $0.5 per run.
- Single-judge matching. It is generous on partial matches; a case on one late order counts for the supplier's late-penalty item. Check `detail.judge` in the private run file.
- The truth set has one snapshot and was built by us. The live analyst's prompt was written after the exploration (a hint caveat). The holdout to aim for is findings in a later portal drop, labelled before a candidate's output is seen.
- Shared `tests/conftest.py` does not switch Langfuse off. Runtime tests write traces to the real project; they are now ignored by reports, but they still cost noise.
- 15 deliberate broad `except` (ruff BLE001) for graceful degradation.

### Next sensible steps

1. Read the mid 28-step result. If it beats mid at 24 steps on found per dollar with acceptable spread, make the change on the live analyst through `update_agent` (`max_steps`, `expected_effect`, `expected_metric`, `problem="analyst_coverage"`). Then check predicted vs observed in `agent_performance` after a few turns.
2. Get the calibration queue labelled and run `calibration agreement`. Adjust the judges where kappa is low.
3. Add a third run for the mid configs, and look at the four never-found categories. That is a coverage problem for the role, not for the judge.
4. When a new portal drop arrives, label its findings as truth v2 before running candidates, and use it as the holdout.
