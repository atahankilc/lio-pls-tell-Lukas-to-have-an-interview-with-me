# Workstream I: Shortage Radar and Negotiator to full strength

For the session that does main-session work (now H). Read first: `CLAUDE.md`, `docs/architecture.md`
("Operating model", "Detectors and workers: step 3", "Knowledge layer: step 2", "Evals: step 4"),
`.claude/context/decisions.md` D-014, D-022 to D-038, `docs/challenge/lio-brief.md` ("Six directions"),
`backend/app/detect/seeds/{entities,detectors}.json`, `backend/app/knowledge/seeds/doc_types.json`,
`backend/app/runtime/seeds/case_types.json`, `backend/app/runtime/roles/case_owner.md`.

**Do not open `docs/acme/private/`** (answer key; hard rule 2). Nothing below may name a part, supplier,
order or file of Acme's as a constant: every input comes through a canonical entity or a `doc_*` table.

## Why

Of the brief's six directions, Contract Guard, Supplier Chaser and Data Detective run end to end.
Shortage Radar and Negotiator are half there. Shortage Radar is the challenge's own title ("Keep the line
running"), and Negotiator gives a money outcome Langfuse can score.

## Part 1: Shortage Radar ("out in 6 days")

**Today:** `stock_below_safety` compares on-hand stock with safety stock, plus open order lines due within
`cover_days`. It ignores consumption, so it cannot say when a part runs out, and it finds nothing on the
live data (D-036). The weekly plan file in the data marks parts "ok" while ignoring safety stock
(`docs/acme/data-map.md`), so a radar that sees further than the customer's own plan is a real finding.

**The data supports more.** The portal has demand (a product master with planned weekly units, and a
weekly production plan workbook with revisions from customer call-offs), a bill of materials, and inbound
shipments with ETA and status (an ERP shipment export and a logistics tracker workbook).
None of it has a canonical form yet.

1. **Entities** (bump `entities.json` version; help text written for any manufacturer):
   - `production_plan`: product, period_start, period_end, quantity, revision, source. The newest
     revision per product and period wins. The weekly plan workbook may need a `production_plan` doc type
     (`doc_types.json`) if intake does not load it as a table; decide by what intake does with it now.
   - `bom`: parent, child, quantity_per, valid_from, valid_to.
   - `inbound_shipment`: shipment, supplier, part, quantity, mode, order_refs, etd, eta, status
     (map onto `booked|in_transit|arrived|delivered|cancelled`), updated_at. Two sources (export and
     tracker) become a `UNION ALL`. Where they disagree on ETA or status, that disagreement is itself a
     finding for later; for now take the newer `updated_at`.
2. **Detector `stockout_projection`** (case type `stock_shortage`, already there). For each part with
   demand, compute daily use from plan × BOM (explode multi-level BOMs). Walk forward day by day over a
   horizon param: on-hand minus use, plus open order lines at the later of planned and confirmed date
   (as `stock_below_safety` does), plus inbound shipments not yet received at ETA (do not count a shipment
   twice when it matches an open order line through `order_refs`). Finding when the projection crosses
   safety stock or zero inside the horizon: `due_at` = the first day below zero (or below safety), summary
   says "below safety on X, out on Y", amount = the pumps (finished goods) that cannot be built × their
   standard cost, else the missing quantity at the order price. Params in the seed: `horizon_days`,
   `working_days` (plan periods say which days build), `max_snapshot_age_days`. Keep `stock_below_safety`.
3. **Case flow:** nothing new. The owner asks the supplier for the earliest date (`ask_supplier_for` is
   there). An expedite that costs money (air freight, premium) goes as a decision request to the buyer.
   Check whether the approval policy in the company model already covers unplanned air freight and use it.
4. **Tests:** synthetic fixtures under `backend/tests/detect/` with invented names. Cover a two-level BOM,
   a shipment that matches an order line (no double count), a plan revision replacing the older one, and a
   part used by several products.

## Part 2: Negotiator (push back on a price increase, by mail)

**Today:** `price_notice_deadline` opens `supplier_price_increase` cases. The resolutions are already
`rejected_contract_held`, `negotiated` and `accepted_per_clause`. The owner can send one objection citing
the clause. Missing: the arguments, a mandate, and the rounds.

1. **Negotiation brief, as a tool** (e.g. `price_position(case_id)` in `app/core/tools.py` or the
   detect/knowledge package, read-only). It is built in code from `doc_contract` (price clause,
   adjustment or index rule, notice period, cap), `cv_part_price` history, `cv_purchase_order_line`
   (annual volume, so what the increase costs per year), and other suppliers' prices for the same part
   or the same component category. Each line cites its source. No model call needed.
2. **Mandate before the first counter-offer.** The owner sends the decider a decision request with the
   brief: A hold the contract price, B accept up to a ceiling the decider sets, C accept. This uses the
   existing `request_decision` and the D-038 batching. Committing to a price is a high-risk intent under
   D-023, so the autonomy checker must refuse a mail that offers a figure no recorded decision allows.
   Add that as a hard check in code (the mail's figures against the recorded mandate), not as a judge rule.
3. **Rounds.** Add a negotiation section to `case_owner.md`. Open with the clause and the cost basis
   question (`ask_supplier_for`). Answer a counter-offer inside the mandate by accepting it in writing.
   Outside the mandate, go back with a new argument from the brief, never the same ask twice (D-035 repeat
   rule). Stop at the supplier's deadline: before it passes, send our objection so the clause right is
   kept. Close `negotiated` with the approved figure and the supplier's written acknowledgement as evidence.
4. **Outcome score.** On close, write a Langfuse score `negotiation_saving` (asked increase minus agreed
   increase, × annual volume, in the case currency), with metadata `customer_id`, `case_id`,
   `resolution`, and `evaluator_version`. Add it to the outcome numbers (`GET /api/runtime/outcomes`).
5. **Tests:** tool output on a synthetic contract and price history; the checker refusing a figure above
   the mandate and passing one inside it.

## Order and rules

- Write the contracts first as a new section in `docs/architecture.md` ("Shortage Radar and Negotiator:
  step 6"): entities, detector, tool, mandate check, score. Get the user's approval, then log it as a
  decision. The same pattern was used for D-028, D-030 and D-032.
- Do Part 1 before Part 2.
- Inspect data on a **copy** of `data/workspace-db/acme.duckdb` in your scratchpad, as in
  `G-detectors.md`. Do not seed `company_v2` or call port 8000 while the live run is on without the
  user's word. Mail goes out only through the product's approved flow.
- Docs describe patterns, not raw rows (hard rule 4).
- Report at the end: findings of `stockout_projection` on live data (count, earliest out date, amount per
  currency, no raw rows), what the mapping could not fill and why, the negotiation cases that got a
  mandate and how they ended, and anything that should become Sourcing Scout (alternative suppliers the
  brief found).

## Status (Sat 12 Dec, end of the first I session)

**Done, committed and live:**
- Part 1 (7b162b7, e5b0b70): entities `product`, `production_plan`, `bom`, `inbound_shipment`
  (entities.json v2) and detector `stockout_projection` (detectors.json v6). The finding states the
  released plan's period, file and the stock at its end. A date past the plan is labelled a projection at
  the standing weekly rate. `max_days_past_plan` = 14 (user's choice). Tests: `tests/detect/test_stockout.py`.
- Part 2 (098fc40, f30d8e1, e60d647):
  - `price_position` tool (`app/detect/negotiation.py`): reads the supplier by key or name, and several
    parts or none (then the parts in the supplier's current price notices);
  - `price_ceiling` on decision options and in `record_decision`;
  - `offer` on send_email and reply_email;
  - mandate hard check in the autonomy gate (`mandate_problem`) and Layer 0 `mandate_respected`;
  - `negotiation_saving` score on close, plus `cases.negotiation_saving_per_year` in outcomes;
  - negotiation rounds in `case_owner.md`.
  - Tests: `tests/runtime/test_mandate.py`, `tests/runtime/test_negotiation.py`.

**Live facts (patterns):**
- 4 stockout findings in a copy of the workspace, two of them labelled beyond the plan.
- Of 18 price notices, 4 are current (one supplier, 4 parts), and the tool fills a complete brief for them.
- Over all 18, the tool finds a contract price for 16 and another supplier's price for 10.

**Open:**
1. Case amounts in older detectors are not credible (jury review relayed by W). The asks:
   - value `confirmation_later_than_requested` / `unconfirmed_due_soon` at line-stop exposure (the
     stockout valuation), not the whole order;
   - give incoterm/drawing mismatches no amount or a flagged estimate;
   - for `contract_expiring`, only the delta at risk;
   - check price units in `price_above_reference`.

   **This waits for the user's yes.** It changes the amounts on live cases.
2. After Negotiator has run live: add `mandate_respected` and `negotiation_saving` per currency to the
   Langfuse dashboards (see `docs/langfuse-views.md`).
3. A `jury-reviewer` pass over Parts 1 and 2.
