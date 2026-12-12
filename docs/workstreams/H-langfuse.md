# Workstream H: Langfuse project views for the evals

Read first: `CLAUDE.md`, `docs/architecture.md` ("Evals: step 4"), `.claude/context/decisions.md`
D-033 to D-036, `docs/challenge/` (the Langfuse side challenge), the `langfuse` skill. Fetch current
Langfuse docs through the docs MCP before using a feature; do not work from memory.

## Goal

Make the Langfuse project show, without our UI, what the evals already produce:

- **Judge calibration over versions**: the experiments `calibration mail_check` and
  `calibration finding_supported` (dataset `gold-<judge>`, run name `<judge> <version> <split>`),
  agreement per run and per version.
- **Outcome funnel over time**: scores `outcome_share_<step>` on the daily `outcomes` trace, tagged
  `customer:<id>`. Score metadata: `evaluator_version` (the funnel definition), `customer_id`, `day`, `cases`.
- **Mail checker in production**: pass and fail rate of the score `mail_check` (1 = pass, 0 = fail) per
  `evaluator_version` (score metadata; same value as `checker_version`, e.g. `checker-v5`), also by
  `intent`, `tier` and `party` (score metadata). Scores written before this change have no metadata;
  their version is only in the comment's first word. Which individual checks fail is **not** a score
  (it sits in the `mail-check` generation's output JSON): show what you can from observations, and
  report the gap instead of working around it.
- **Spend by kind**: cost by observation name. The names the code writes today:

  | Group | Observation names |
  |---|---|
  | worker | `worker-step` |
  | agent turns | `agent-turn`, `agent-step`, `agent-closing-note` |
  | intake | `ingest-document`, `document-transcription`, `document-extraction`, `document-question`, `map-entity`, `extract-company-model` |
  | detection | `triage` |
  | mail checks | `mail-check` |
  | evals | `judge-<evaluator>`, `calibration-subject`, `finding-benchmark`, `benchmark-finding-match` |

  `judge-<evaluator>` is one name per evaluator. If a widget filter cannot match a prefix, list the
  names you find in the project. Names in the project that fit no group go in your report.
- Score configs for the code checks (`evidence_in_source`, `decision_respected`, `mail_complete`,
  `recipient_allowed`, `no_tool_errors`, `email_well_formed`) so they render as typed scores. These
  scores carry `evaluator_version`, `evaluator_kind`, `agent_id` and `agent_version` as metadata.

Work through the Langfuse project MCP (dashboards, widgets, score configs). Read traces and scores
freely; do not delete datasets, experiments, traces or scores, and do not create evaluators that run
on production traces (the evals are run by our code, D-033).

## Paths you own

`docs/langfuse-views.md`: what exists in the project, where, and what each view answers. No code
changes. Do not edit `.claude/context/`, do not commit. End with that file and a short report of anything
the data could not show (missing metadata, names that do not group), which is input for the main session.

## Status (Sat 12 Dec)

Done: both dashboards and six code-check score configs exist; `docs/langfuse-views.md` is final.
checker-v6 will not come, so the mail checker widget stays. Open: when Negotiator scores arrive
(`mandate_respected`, `negotiation_saving` with metadata `currency`, `evaluator_version`), add a
widget for each to the "Outcomes" dashboard (see I brief, Status).

