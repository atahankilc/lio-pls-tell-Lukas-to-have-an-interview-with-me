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
