# Workstream H: Langfuse project views for the evals

Read first: `CLAUDE.md`, `docs/architecture.md` ("Evals: step 4"), `.claude/context/decisions.md`
D-033 to D-036, `docs/challenge/` (the Langfuse side challenge), the `langfuse` skill. Fetch current
Langfuse docs through the docs MCP before using a feature; do not work from memory.

## Goal

Make the Langfuse project show, without our UI, what the evals already produce:

- **Judge calibration over versions**: the experiments `calibration mail_check` and
  `calibration finding_supported` (dataset `gold-<judge>`), agreement per run and per version.
- **Outcome funnel over time**: scores `outcome_share_*` on the daily `outcomes` trace per customer.
- **Mail checker in production**: pass and fail rates per `checker_version` (trace metadata), and the
  checks that fail most.
- **Spend by kind**: cost by observation name groups (worker, agent turns, intake, detection, mail
  checks, evals).
- Score configs for the code checks (`evidence_in_source`, `decision_respected`, `mail_complete`,
  `recipient_allowed`, `no_tool_errors`, `email_well_formed`) so they render as typed scores.

Work through the Langfuse project MCP (dashboards, widgets, score configs). Read traces and scores
freely; do not delete datasets, experiments, traces or scores, and do not create evaluators that run
on production traces (the evals are run by our code, D-033).

## Paths you own

`docs/langfuse-views.md`: what exists in the project, where, and what each view answers. No code
changes. Do not edit `.claude/context/`, do not commit. End with that file and a short report of anything
the data could not show (missing metadata, names that do not group), which is input for the main session.
