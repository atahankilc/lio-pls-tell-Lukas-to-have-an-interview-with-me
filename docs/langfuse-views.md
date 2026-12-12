# Langfuse project views

What exists in the Langfuse project beyond raw traces, where to find it, and what each view answers.
Built through the Langfuse project MCP (workstream H, `docs/workstreams/H-langfuse.md`). Views read
what our code writes; nothing here runs an evaluator on production traces (D-033).

## Dashboards

### Outcomes: does the work get done?

Answers: of the cases the company opened, how many got owned, asked, decided and resolved, and who
ended the resolved ones. This is the product's main number: agents that talk a lot but resolve
nothing show up here as a gap between "decided" and "resolved".

Source: `app/evals/funnel.py` `snapshot()`, one `outcomes` trace per customer and day (tags
`outcomes`, `customer:<id>`), with scores:

- `outcome_share_<step>`: share of the customer's cases that reached the step (owned,
  first_question, decision_requested, decided, resolved).
- `outcome_resolved_by_<who>`: share of all cases resolved by `supplier`, `enforced` or `decision`
  (D-039).
- Metadata on every score: `evaluator: outcome_funnel`, `evaluator_version` (FUNNEL_VERSION),
  `customer_id`, `day`, `cases`.

| Widget | Chart | Shows |
|---|---|---|
| Outcome funnel (text) | Markdown | What the steps and the three resolution kinds mean. |
| Funnel: share of cases per step | Vertical bar | Average share per step over the selected range. Set the range to one day for a single snapshot. |
| Who ended the resolved cases | Bar time series | `outcome_resolved_by_*` per day. |
| Funnel over time | Line time series | `outcome_share_*` per day. |

All three charts filter on `evaluator_version = 2` (score metadata), so a change to the funnel
definition never mixes with older days. The single version-1 snapshot (12 Dec, no metadata) is not
shown. When FUNNEL_VERSION is bumped, update the three filters.

First v2 values (12 Dec, Acme, 67 cases): owned 100 %, first question 72 %, decision requested 30 %,
decided 22 %, resolved 1.5 % (1 case, enforced).

### Evals: judges, mail checker, spend

Answers three questions: can we trust each judge version, how often does the mail checker stop a
mail in production, and where the model money goes.

| Widget | Chart | Shows |
|---|---|---|
| Evals (text) | Markdown | What calibration, the checker score and the spend groups mean. |
| Calibration runs | Markdown with links | The held-out runs per judge version, linked to Langfuse's experiment pages. |
| Mail checker in production: pass rate | Line time series | `mail_check` average: all scores that carry a version, plus `checker-v5` alone (score metadata `evaluator_version`). |
| Mail checker pass rate by mail intent | Vertical bar | Pass rate per `intent` (score metadata): info_request, decision_request, status_request, question, commitment. |
| Spend by kind of work (production) | Horizontal bar | Sum of `totalCost` per generation name, environment `default`. |
| Spend: production vs experiments | Bar time series | Cost per time bucket, `default` against `sdk-experiment`. |

**Calibration lives on the experiment pages, not in a chart.** Dashboard widgets cannot use
`experimentName` or `datasetRunId` as a dimension, so agreement per run cannot be charted. Each
calibration is an experiment on dataset `gold-<judge>`, run name `<judge> <version> <split>`, with
`judge_agrees_with_label` per item, and since 7c53b2e `judge_agrees_on_fail` (mean = TPR) and
`judge_agrees_on_pass` (mean = TNR). Compare runs under Datasets → `gold-mail_check` or
`gold-finding_supported` → Experiments. Agreement on held-out items (12 Dec): mail_check v3 0.74,
v4 0.78, v5 0.81; finding_supported v1 0.85, v2 0.87. That is agreement, not the bar. The bar now also
has to hold on labels that are not mutations; finding_supported v2 caught 0 of 3 real bad cases, so no
judge is calibrated today (`judge_calibrations`).

**When the checker version changes**, add or replace the `checker-v5` query in "Mail checker in
production".

Spend groups (generation names; agent turns dominate, about 80 % of all cost so far):

| Group | Names |
|---|---|
| agent turns | `agent-step`, `agent-closing-note` |
| workers | `worker-step` |
| intake | `ingest-document`, `document-transcription`, `document-question`, `document-extraction`, `map-entity`, `extract-company-model` |
| mail checks | `mail-check` |
| evals (production) | `judge-<evaluator>` |
| calibration | `calibration-mail-check`, `calibration-judge-<evaluator>`, `calibration-subject`; before c4e63de they ran as `mail-check` and `judge-*` |
| benchmark | `finding-benchmark`, `benchmark-finding-match` |
| other | `live-smoke` (manual smoke tests) |

`triage` (detection) has no cost in Langfuse so far.

## Score configs

NUMERIC 0 to 1, one per code check: `evidence_in_source`, `decision_respected`, `mail_complete`,
`recipient_allowed`, `no_tool_errors`, `email_well_formed`, each with a description of when it fails.
Older configs from before: `human_email_quality`, `human_finding_supported` (boolean, annotation),
`open coding`, `pass or fail`.

## What the data cannot show

- **One customer at a time.** Score views cannot group by trace tag, so averages pool customers.
  With one live customer this does not matter. Once Nordholz runs (F), each chart needs a
  `customer:<id>` tag filter or one copy per customer.
- **Which mail checks fail.** The per-check result sits in the `mail-check` generation's output JSON,
  not in a score.
- **Score configs are not linked.** Our code writes scores without `config_id`, so the configs
  document the checks but do not validate or type them. Passing the config's id when scoring
  (`create_score(..., config_id=...)`, looked up by name) would link them.
- **Traces named `experiment-item-run` and "unknown".** Every calibration and benchmark item is
  one Langfuse experiment trace, root span `experiment-item-run`, in environment `sdk-experiment`
  (2,026 of about 4,300 traces by 12 Dec, so they dominate trace counts, not cost). Their child
  observations (`experiment-item-task`, `experiment-item-evaluation`, `agree`, and the judge calls
  `mail-check` and `judge-finding_supported`) carry no trace name and show as "unknown". Filter the
  environment to `default` to see only the running company; the spend charts here do.
- **Metadata cannot be a dimension.** Pass rate per checker version or per intent needs one query
  per value (at most 5 per widget).
- **Money.** `money_resolved_by` is per currency and is not sent to Langfuse. The UI or the API has to
  show it.
