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

## Not built yet (rest of the H brief)

- Judge calibration over versions (experiments `calibration mail_check`, `calibration finding_supported`).
- Mail checker in production: `mail_check` pass rate per `evaluator_version` (score metadata since
  9fad54a; older scores carry the version only in the comment).
- Spend by observation-name group.
- Score configs for the code checks.

## What the data cannot show

- **One customer at a time.** Score views cannot group by trace tag, so averages pool customers.
  With one live customer this does not matter. Once Nordholz runs (F), each chart needs a
  `customer:<id>` tag filter or one copy per customer.
- **Which mail checks fail.** The per-check result sits in the `mail-check` generation's output JSON,
  not in a score.
- **Money.** `money_resolved_by` is per currency and is not sent to Langfuse. The UI or the API has to
  show it.
