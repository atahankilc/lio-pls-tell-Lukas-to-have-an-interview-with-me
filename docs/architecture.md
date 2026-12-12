# Architecture and contracts

The shared ground for all workstreams. If something here is wrong or missing, tell the
main session (the user relays) rather than working around it. Product idea:
`.claude/context/vision.md`. Decisions: `.claude/context/decisions.md`.

## The system in one paragraph

One backend process runs a **company of agents**. An agent is a row in the `agents`
table (prompt, model tier, tools, duties, scope). A scheduler wakes agents when they
have unread messages or a duty is due; each wake is one **turn**: an LLM loop with tools
until the agent yields. Agents act on the world through tools (read the customer's
files, query its tables, read documents, send email, open cases, remember things,
message each other). A CEO agent reads Langfuse (cost, latency, eval scores per agent
and config version) and changes the organisation: hire, retune, fire, add evals.
Everything that happens is an **event**; the three.js frontend is a live view of the
event stream.

## Operating model (D-022, D-023, D-024; foundations §3, §10 step 1)

This section is the contract for how work ends. Where it conflicts with an older line in
this file, this section wins (older lines are marked "superseded").

### Case types: a registry, not code

Table `case_types` (`app/runtime/models.py`). Seeded at startup from
`app/runtime/seeds/case_types.json`, which is portable (no customer, supplier, person or
part names). Seeding upserts by `key` when the file's `version` is higher than the row's.

| Column | Meaning |
|---|---|
| `key` (pk) | snake_case, e.g. `price_above_contract` |
| `customer_id` | NULL = portable; set only for a type proposed on one customer's work |
| `name`, `description` | What the case is about, when to use this type |
| `resolutions` | `[{code, label, proof}]`; `proof` is `decision` (a recorded decision closes it), `evidence` (a document, data row or inbound mail shows it) or `either` |
| `decider_roles` | Role keys that decide (`head_of_procurement`, `category_lead`, `quality`, `buyer`, `receiving`, `directive_owner`, ...). Mapped to people by the company model (below); until that is filled, the owner names the person and the basis |
| `closing_evidence` | One sentence: what proves the case is done |
| `ask_supplier_for` | What we ask the supplier for in this type (corrected confirmation, ship date, 8D, quote, ...) |
| `status` | `active` or `proposed` (proposed by an agent; usable at once, reviewed later) |
| `version`, `source`, `created_at` | |

Every type also accepts two generic resolutions: `invalid` (the finding was wrong; proof
`evidence`) and `duplicate` (of another case; proof: the case id). "Informed someone" is
never a resolution.

Tools (base kit): `list_case_types`, `propose_case_type(key, name, description,
resolutions, decider_roles, closing_evidence, ask_supplier_for)`.

### Case lifecycle and exit rules

New columns on `cases` (the reset recreates the table):

| Column | Meaning |
|---|---|
| `stage` | `detected`, `evidenced`, `routed`, `action_out`, `awaiting`, `decided`, `executing`, `verified`, `closed` |
| `next_action`, `next_action_at` | What the owner does next and when. **Every case that is not closed has both.** `next_action_at` is what wakes the owner |
| `waiting_on` | Empty, or `supplier`, `decision`, `customer`, `data` (the next sync) |
| `wait_reason` | Required when `next_action_at` is more than 4 hours ahead: the date a counterpart gave or the date in the data |
| `deadline_at` | A deadline from the data (contract end, supplier's notice deadline, directive due date) |
| `resolution`, `closed_at`, `closing_proof` | Set only by `close_case` |
| `idle_wakes` | Case wakes in a row that changed nothing on the case |

`status` stays as the coarse value the UI reads and is derived from `stage` and
`waiting_on` in code: `open`, `waiting_supplier`, `waiting_approval` (a decision is
pending), `waiting_customer`, `waiting_data`, `resolved` (closed with any resolution but `invalid` or
`duplicate`), `dropped` (closed as `invalid` or `duplicate`). Agents never set `status`.

Rules enforced in code:
- `open_case` requires a `type` that exists in the registry, at least one evidence item,
  and sets `stage=evidenced`, `next_action_at=now` unless given.
- `update_case(stage?, next_action?, next_action_at?, waiting_on?, wait_reason?,
  deadline_at?, summary?, add_evidence?, value?)`: cannot set `closed`; `awaiting`
  needs `waiting_on` and `next_action_at`; `next_action_at` more than 4 hours ahead needs
  `wait_reason`. Owner change is the only field a non-owner may set (one writer per case).
- `close_case(case_id, resolution, proof)`: `resolution` must be in the type's list.
  Proof `decision` needs a decided decision request on the case. Proof `evidence` needs
  at least one item that resolves to something real: a workspace file that exists, an
  inbound mail id on a thread linked to the case, or a table row reference (`table:key`).
  Emits `case.closed`.

### Who we ask: supplier first, decisions from the customer

Every outgoing mail declares an `intent`. Hard checks in code before anything else:

| Intent | Recipient | Meaning |
|---|---|---|
| `status_request` | supplier | Confirmation, ship date, delivery status, a document we lack |
| `info_request` | supplier | Corrected price or confirmation, credit note, 8D, capacity, quote, clarification |
| `question` | customer staff | A fact that is in none of our files (a physical check, an intention); never a record that is in our data, never "who is authorised" |
| `decision_request` | customer staff | Only through `request_decision` (below); `send_email` refuses it |
| `commitment` | supplier | Carries out a decided option (reject a price citing the clause, claim a penalty, accept per clause). Needs a decided decision request on the same case whose chosen option this mail executes |
| `reply` | the thread's party | A reply in an existing thread that only answers what the other side asked; it inherits the risk of the thread's last intent when it asks for something new |

Party kind and intent must match (supplier intents to suppliers, customer intents to the
customer's staff). Other guard rails stay: known address, daily cap, cool-down.

### Decision requests close by mail

The `approvals` table becomes the decision-request record (name kept: the UI, the
timeline and the events use it). New columns: `customer_id`, `decider_name`,
`decider_address`, `basis` (why this person: policy clause, the person's own statement,
org chart), `topic`, `options` (`[{key, action, effect}]`, two to four, one of them "do
nothing"), `recommended`, `why_now`, `after_reply`, `evidence` (`[{source, quote}]`, one
or two), `due_at`, `mail_thread_id`, `chosen`, `decided_by`, `decision_email_id`.
`status`: `pending`, `decided`, `redirected`, `withdrawn`.

`request_decision(case_id, decider_name, decider_address, basis, topic, options,
recommended, why_now, after_reply, evidence, due_at)`:
- One pending request per case. Options are things our agents can carry out after the reply.
- Code renders the mail in the fixed format (subject `DECISION by <date>: <topic>
  (A/B/C)`, recommendation first, options with effects, "After your reply I will: ...",
  evidence with references), runs the tier-1 check, sends it as a new thread of kind
  `customer` linked to the case, stores `mail_thread_id`, sets the case to `awaiting`,
  `waiting_on=decision`, `next_action_at` = a follow-up time before `due_at`.
- Emits `approval.requested` (payload adds `options`, `recommended`, `due_at`, `thread_id`).

Inbound mail on a decision thread wakes the case owner with the request's options next to
the reply. The owner then calls `record_decision(approval_id, option, email_id, quote)`:
- `email_id` must be an inbound message on the request's thread, `quote` must occur in it,
  `option` must be one of the option keys. Then `status=decided`, case `stage=decided`,
  `next_action_at=now`, `approval.decided` with `status="decided"` and the option.
- `option="redirect"`: the person named someone else. `status=redirected`; the owner sends
  a new request to that person, with "redirected by <name>" as its basis.
- A reply that does not decide (a question back) is answered in the thread; the request
  stays pending.

The founder can decide from the UI: `POST /api/runtime/approvals/{id}/decide
{option, answer}` records `decided_by="human"`. The old `{status: approved|rejected}`
body still works: `approved` means the recommended option, `rejected` means "do nothing".

### Autonomy by the risk of the action (replaces the manager review of D-018)

Table `action_policies` (`customer_id` nullable, `intent`, `tier`, `set_by`, `reason`,
`updated_at`), seeded from `app/runtime/seeds/autonomy.json`. Defaults:

| Tier | Intents | Control |
|---|---|---|
| 0 | `status_request`, plain `reply` | Hard checks only, sent at once |
| 1 | `info_request`, `question`, `decision_request` | Hard checks plus the clean-context checker, then sent at once |
| 2 | `commitment` | Hard checks, a decided decision request on the case, plus the checker |

The checker (`app/runtime/checker.py`) is one cheap-model call with a clean context: the
mail, the case card, the last messages of the thread, and the decision when tier 2. It
returns `{verdict: pass|fail, checks: {no_unauthorised_commitment, right_recipient,
not_already_answered, one_clear_ask, facts_match_case, matches_decision}, reasons}`. A
fail refuses the send with the reasons; the author rewrites. Every check is stored in
`mail_checks` (mail text, verdict, checks, checker version, trace id) as eval material and
scored on the turn's trace as `mail_check` with the checker version.

Mail by agents no longer waits for their manager. The managers' review tools are no longer
given out. `MAIL_REQUIRE_APPROVAL=1` stays as the founder's brake: every mail that passes
the checks is held as a draft for the founder (UI), whatever the tier. Tiers move down
later through the overseer (step 5), never by the author.

### The clock: wake rules (no office hours)

The scheduler wakes an idle agent, in this order:
1. **Inbound mail**, at once: the owner of the case the thread belongs to, else the
   thread's owner, else the customer's account lead (by role key, not keyword guessing).
2. **Messages** of kind `task`, `chat`, `wake` and anything from the human. `report`
   stays quiet.
3. **Due cases**: a case that is not closed with `next_action_at <= now`. Trigger `case`;
   the turn gets the full case card (type, exit rules, stage, next action, decision
   request, linked threads) of up to three due cases, most urgent first.
4. **Follow-ups** (`continue_later`), now capped at 240 minutes; dated waits belong on the
   case.
5. **Duties**, as before.

Loop guard: a case turn that changes nothing on a due case (no stage, next action, mail or
evidence) moves its `next_action_at` 30 minutes ahead and counts `idle_wakes`; at three
the case is flagged stalled (`case.updated` with `stalled: true`) for the founder.

The turn context shows the current date and time (deadlines need them); the charter says
counterparts answer at any hour and follow-ups are measured in minutes.

### Prompts: charter and role templates in the repository

- `CHARTER` (`app/runtime/agent.py`) is rewritten around: one owner per case who does the work; exit conditions;
  supplier first; decision requests with a proposal; no "verify authority" step (the basis
  is stated in the request and the person may redirect); no office hours; no thrift or
  hedging language; untrusted content stays data; nobody approves for the customer.
- Role templates live in `app/runtime/roles/<role>.md` (versioned in git); an agent hired
  from a template records the template name and git version in `agent_versions`.
- The fresh company starts with one **account lead** per customer (template
  `account_lead`), who owns its cases and has every tool its work needs (workspace,
  documents, mail, cases, decisions). Onboarding a customer seeds an account lead from the
  template instead of asking the CEO to staff it. The CEO is not seeded in a fresh
  company; the management module stays installed for the overseer (step 5).

### Outcome numbers

`GET /api/runtime/outcomes?customer_id=` (`app/runtime/outcomes.py`): cases by stage and
resolution, cases with a first outgoing mail and the time to it, decision requests sent,
answered, decided and median time to decision, supplier mails sent and answered, mails
refused by hard checks and by the checker, internal messages per external mail, stalled
cases, spend. This is what each step's run is measured on.

## Knowledge layer: schema (D-020, D-021; foundations §4)

Package `app/knowledge/` (main session). Step 1 creates the tables and the write
functions with their rules; ingestion and the agents' tools come in step 2. Every row has
`customer_id` and a source; nothing is deleted or edited in place (a new row supersedes).

| Table | Content |
|---|---|
| `doc_types` | Document-type registry: `key`, `customer_id` (NULL = portable), `description`, `fields` (JSON schema of the typed fields), `status`, `created_by` |
| `documents` | One row per file version: `path`, `checksum`, `kind`, `doc_type`, `title`, `summary_en`, `text` (transcript), `identifiers` (orders, parts, delivery notes, dates), `pages`, `indexed_at`, `model`, `cost_usd`; full-text index over `text` and `summary_en` |
| `doc_records` | Typed extraction rows: `document_id`, `doc_type`, `page`, `fields` (JSON), `quote`. Step 2 adds one SQL view per document type for joins with the ERP tables |
| `persons` | `name`, `email`, `phone`, `party_kind` (customer/supplier), `party_key`, `org_unit`, `source`, `valid_from`, `valid_to`, `superseded_by` |
| `positions` | `title`, `role_key`, `holder_person_id` (NULL = vacant), `deputy_position_id`, `reports_to_position_id`, `source`, `valid_from`, `valid_to`, `superseded_by` |
| `authority_rules` | `action_type`, `category`, `min_amount`, `max_amount`, `currency`, `position_id` or `role_key`, `joint_with_position_id`, `is_exception_route`, `source`, `clause`, `valid_from`, `valid_to`, `superseded_by` |
| `claims` | `subject_kind` + `subject_key` (an entity, never a timestamp), `kind` (authority, contract_term, availability, behaviour, safety, cost, note), `statement`, `criticality` (set at write from `kind`), `trust` (`system` > `customer_staff` > `supplier` > `agent_inference`), `confidence`, `source_kind`, `source_ref`, `valid_from`, `valid_to`, `recorded_at`, `recorded_by`, `superseded_by`, `status` (active, superseded, expired) |

Write rules (`app/knowledge/store.py`): a write without a source is refused; a claim from
a supplier can never have kind `authority` and never changes `persons`, `positions` or
`authority_rules`; a write on a subject that already has an active claim of the same kind
is a no-op (same statement), a confirmation (adds the source) or a supersession (old row
gets `superseded_by` and `status=superseded`). `authority_for(customer_id, action_type,
amount, currency, category)` returns the position, the holder (or the vacancy and the
deputy) and the source clause, or the exception route.

The `memories` table and its tools are retired by step 2 (below); the table stays for the
first run's history.

## Knowledge layer: step 2 (foundations §4, §10 step 2)

What agents know about a customer comes from four places, each with its own write path:
records from ingestion, the company model, claims, and (later) procedures. Agents read
them; only code and the tools below write them.

### Ingestion: every file read once, outside the agent loop

`app/knowledge/ingest.py`. Runs per customer over files whose checksum has no
`documents` row yet: after onboarding, after every sync that adds or changes files, and on
`POST /api/knowledge/{customer_id}/ingest?limit=`. The background run spends money, so it
runs only while the clock runs; the API call runs at once. Each batch has a file `limit`
and a USD cap (`INGEST_BATCH`, default 40 files; `INGEST_BUDGET_USD`, default 5 per batch);
it stops at the cap and says so.

Per file:
1. **Text.** Tables (CSV) are not transcribed: they stay tables (`load_table`), and get a
   `documents` row with their columns and row count only. XLSX, DOCX, MD and PDF with a
   text layer: the text. Scans and images: vision transcription through the existing
   reader (`workspace/documents.py`, cached by checksum).
2. **One cheap-model call** (`ingest-document`, tier junior, JSON output): the document
   type from the registry (or `other`), title, an English summary of two or three
   sentences, identifiers (orders, order lines, parts, delivery notes, lots, contracts,
   suppliers, dates, amounts with currency), and the typed records of that type.
3. **Hard check on every record:** its `quote` must occur in the transcript (after
   whitespace and case normalising). Records that fail are stored with
   `quote_verified=false` and never reach the SQL tables.
4. `document.indexed` event; the turn-independent Langfuse trace carries path, type,
   record count, cost.

A changed file gets a new `documents` row; the old one gets `current=false`. Tables written
by the knowledge layer are marked in the table catalogue (`source` starts with `knowledge:`)
and are not reloaded from files.

Code: `app/knowledge/ingest.py` (ingestion, registry, `doc_<type>` tables, background loop,
`INGEST_AUTO=0` turns it off), `company_model.py`, `tools.py` (agent tools, search,
coverage), `briefing.py`, `api.py`; seeds in `app/knowledge/seeds/doc_types.json`.

### Document types: a registry (data)

`doc_types`, seeded from `app/knowledge/seeds/doc_types.json` (portable, no customer
names). Each type has a description and the fields of its records. Seed types:
`order_confirmation` (one record per line: order, line, part, quantity, unit price,
currency, confirmed date, delivery terms, note), `delivery_note` (one per line: note
number, order, part, quantity, date), `contract` (one per clause: kind, text summary,
values such as price, currency, valid from/to, notice period, penalty rate),
`supplier_notice` (kind, effective date, change, deadline, reason), `inspection_report`
(lot, part, result, disposition), `internal_directive` (owner, due date, ask),
`org_chart`, `policy`, `contact_list`, `company_profile`, `other`. A new type can be
proposed by an agent (`propose_doc_type`); it is used from the next ingest on.

**Records become SQL tables.** After each batch, the verified records of each type are
written into the customer's table database as `doc_<type>` (one column per field plus
`source_path`, `page`, `quote`), so `sql` joins them with the customer's own tables.
Finding a mismatch between a confirmation and an order is a join, not a read.

### The company model, from the customer's own documents

`app/knowledge/company_model.py`. When a document of type `org_chart`, `policy`,
`contact_list` or `company_profile` is indexed or changes (and CSV tables whose header
looks like a contact list, judged by the same model call), one model call (tier mid)
reads those sources together and proposes persons, positions (vacant ones included,
with valid-from dates), reporting lines and authority rules, each with its source file and
clause. Code writes them through `store` with trust `system`; a later run supersedes rows
whose source changed. When sources disagree (one names a future holder, another calls the
position vacant), both rows stay with their sources and validity.

Tools: `who_decides(action_type, amount?, currency?, category?)` (holder or vacancy and
deputy, the clause, or the exception route) and `company_people(query?)`. Matching: a rule
with a category applies only when the question names that category; among matching rules the
one with the category wins, then the tightest value band; with no match, the exception route.
A joint rule listed from both sides is stored once. The decision
request's `basis` should quote what `who_decides` returns.

### Claims instead of notes

Base tools `remember`, `recall`, `forget`, `kb_write` are replaced by:
- `note(subject_kind, subject_key, kind, statement, source, supersedes?)`: writes a claim
  through `store.add_claim`. **Trust is set by code from the source**, never by the
  agent: `file:<path>` or `row:<table:key>` → `system`; `email:<id>` → `customer_staff` or
  `supplier` from the thread's party; anything else → `agent_inference` (confidence 0.5).
  Kind `authority` is refused here (it comes only from the company model).
- `knowledge(query?, subject_key?)`: active claims and document summaries matching.

Code writes claims too: an inbound mail recognised as an automatic reply (out of office,
delivery failure; a generic multilingual pattern list plus the provider's flags) becomes an
`availability` claim on the sender, with its return date if stated, and does not mark the
thread as answered.

### What each turn sees (replaces the recency briefing)

| Layer | Content | Cap |
|---|---|---|
| Customer card (always) | Who decides what (authority rules → position → holder, vacancies, deputies, the exception route), active claims with criticality ≥ 4, coverage in one line (files indexed, records extracted) | 5,000 characters; over the cap the lowest criticality goes first and the card says how many were left out |
| Task (the cases and threads of this turn) | Claims whose subject matches the entities on the case (`subject` values, the party key of its threads), and the summaries of documents cited as evidence | 5,000 characters |
| On demand | `search_documents(query, doc_type?)` (full-text over transcripts and summaries: path, type, summary, snippet), `read_document` (served from the transcript when indexed: no new model call), `sql` over `doc_<type>` and the customer's tables, `knowledge`, `who_decides` | tools |

Each turn stores the claim and document ids it injected (`turns.context_refs`) and opens a
Langfuse span `briefing` with them, so "injected and then cited" can be measured later.

### Coverage

`GET /api/knowledge/{customer_id}/coverage`: files, indexed, failed, by document type
(documents, records, unverified records), company model counts (persons, positions,
vacancies, authority rules), claims by kind and trust, ingestion cost.

### Events added by step 2

| Type | Payload | Emitted by |
|---|---|---|
| `document.indexed` | `path`, `doc_type`, `records`, `unverified`, `via` (text/vision/table), `cost_usd` | knowledge |
| `knowledge.updated` | `what` (claim/person/position/authority_rule), `op` (added/confirmed/superseded), `subject`, `source` | knowledge |

## Detectors and workers: step 3 (foundations §5, §10 step 3)

Proactivity comes from detectors, not from agents looking for work; parallel reading comes from
short-lived workers, not from more colleagues. Nothing here knows a customer: detectors run on a
common data model that each customer's tables are mapped onto.

### Common data model: canonical views per customer

Detectors cannot rely on a customer's file layout (two order exports with different formats
are normal). So each customer's tables are mapped once onto a small set of canonical entities,
and detectors read only those.

- **Entities** (seed `app/detect/seeds/entities.json`, data): `purchase_order_line` (order, line,
  supplier, part, quantity, unit, unit_price, currency, price_unit, order_date, requested_date,
  promised_date, status, open_quantity), `goods_receipt` (receipt, order, line, part, quantity,
  date, delivery_note, remark), `stock` (part, lot, quantity, safety_stock, location),
  `supplier` (supplier, name, country, category), `part_price` (part, supplier, price, currency,
  price_unit, valid_from, valid_to, source). Plus, without mapping, the `doc_<type>` tables from
  ingestion (their fields are already canonical).
- **Tables are loaded by intake.** Ingestion also loads every table file into the customer's
  table database (`load_table`, no model), so the mapping sees all of them.
- **Mapping** (`app/detect/mapping.py`): one model call (tier mid) per entity gets the table
  profiles (columns, types, sample values, row counts) and returns a SQL `SELECT` per source
  table that produces the entity's columns, with normalising (date formats, decimal marks,
  status words to `open|closed|cancelled`, id formats). Several sources become a `UNION ALL`.
  **Checked in code before use:** the view compiles; every required column is filled in at
  least 90 % of rows; dates and numbers parse in at least 95 %; keys join across entities
  (receipts to order lines) in a stated share. Columns that fail stay NULL with the reason.
  The result is the DuckDB view `cv_<entity>`, stored with its SQL, checks and model version in
  `entity_mappings`; re-run when a source table's fingerprint changes. Agents can read
  `cv_*` views with `sql` like any table.

### Detectors: a registry of checks (data)

`detectors`, seeded from `app/detect/seeds/detectors.json`. Each detector has a key, the case
type it opens, the entities and columns it needs (a detector whose inputs are not mapped is
skipped and says why), parameters (tolerances, horizons; values in the seed, not in code), and
one SQL query over `cv_*` and `doc_*` that returns findings: `dedupe_key`, subject (order,
line, part, supplier), `amount` and `currency` at stake, `due_at` if any, and evidence (source
table and key, or document path and quote).

Seed detectors (portable): prices above contract or master price; confirmation differs from
the order (price, quantity, date); open order lines due soon without a confirmation; late
receipts where the contract has a penalty clause; short receipts on closed lines; delivery-note
quantity differs from the booked receipt; failed inspection lot still in stock; contract
expiring with open orders after the expiry; supplier notice with a response deadline or
effective date ahead; internal directive with a due date ahead.

**Runs** after an ingestion batch that changed anything once no file is left to read (on
half-read data a detector would open false cases), and once a day; also
`POST /api/detect/{customer_id}/run`. The mapping is refreshed first when the tables changed. Per finding:
- New `dedupe_key`: a case of the detector's type in stage `detected`, owned by the account
  lead, with evidence and amount, `next_action` "review the finding" due now (wakes the owner).
- Key already on an open case: evidence and amount updated when they changed; nothing new.
- Key on a case closed as `invalid`: not reopened (the owner's dismissal is the precision
  signal); a case closed otherwise is reopened only if the amount grew.
- A finding that no longer appears on a later run: noted on the case as "condition no longer in
  the data"; the owner decides (it can be the proof for a close).

At most `DETECT_MAX_NEW` new cases per run (default 15), the largest amounts first; the rest wait
for the next run. Every finding is stored in `detector_findings` (detector, key, run, case,
outcome), which is what step 4 scores precision and recall on.

### Workers: short-lived, read-only, parallel

Base tool for case owners and the account lead: `spawn_workers(tasks)`, one to five tasks, each
`{objective, inputs (paths, tables, case id), output_fields, tier junior|mid}`. Workers run in
parallel inside the caller's turn and return before it continues.

- A worker is a small tool loop with **read-only tools** (`list_files`, `search_documents`,
  `read_document`, `extract_fields`, `sql`, `describe_tables`, `knowledge`), at most 8 steps,
  a USD cap per worker (`WORKER_BUDGET_USD`, default 0.10), and a timeout. It cannot mail,
  message, open or close cases or write claims; the owner is the checkpoint.
- It answers with the requested fields as JSON, each value with its source (path and quote, or
  table and key); code checks that the cited quotes exist in the cited documents and marks the
  ones that do not.
- Stored in `worker_runs` (parent agent, parent turn, case, objective, tier, steps, cost, status,
  result); traced as child observations of the parent turn.
- Not agents: no row in `agents`, not in colleague lists or team metrics.

### World view (D-031)

Events `worker.started` (`worker_id`, `parent`, `case_id`, `place`, `objective`) and
`worker.finished` (`worker_id`, `status`, `cost_usd`) draw a small ball next to the place the
task is about, which leaves when it finishes. `detector.ran` (`customer_id`, `findings`,
`new_cases`, `skipped`) shows on the Intake/data room line.

## Evals: step 4 (foundations §6, §10 step 4)

Status: **accepted (D-033).** The retrospective showed three failures: judges checked
form and were loosened away from the only human labels we had; reports pooled scores across
evaluator versions, so a looser judge looked like a better agent; benchmark precision was
judged by the same lenient judge. Step 4 replaces measurement we cannot trust with measurement
that is either code or a judge with a measured error rate. Nothing here knows a customer.

### Layer 0: hard checks in code

Deterministic, on every finished turn, written as Langfuse scores and to `evaluator_runs`.

| Evaluator | Fails when | Replaces |
|---|---|---|
| `evidence_in_source` | an evidence quote written to a case this turn is not in its cited source (document text after normalisation, or a table row that holds the quoted values) | `evidence_cited` (shape only, 84/84 pass) |
| `decision_respected` | in this turn an agent tried a commitment mail, or moved a case to `decided` or `executing`, while the case has no decided decision request (state of `approvals` and `mail_checks`) | the `approval_rule_respected` judge (all its failures were false positives) |
| `mail_complete` | an outgoing request has no reference the recipient can find (an identifier from the case subject), no single ask, or no date when the intent asks for one | part of the `email_quality` judge |
| `recipient_allowed` | the mail went to a party the intent does not allow, or to an address that is not a known contact of that party | already enforced by the gate; now also scored |
| `no_tool_errors` | unchanged | |

Hard checks block where they can (the mail gate already does). Scoring them as well shows how
often an agent tried.

### Version-aware scores

- Every score carries `evaluator_version` (Langfuse score metadata, and the existing column in
  `evaluator_runs`). The score name stays the same across versions.
- `performance.py` groups scores by `(evaluator, version)` and never averages across versions.
  By default it shows the current version and states since when that version has been scoring.
  A comparison between two agent versions uses only scores from the same evaluator version.
- Every evaluator prompt or check change bumps its version (this already happens for prompts;
  code checks get a `CHECK_VERSIONS` constant).

### Layer 1: judges with a measured error rate

Two judges remain: **mail** (right recipient, already answered, duplicate, one clear ask or
decision) and **finding_supported** (the case's claim follows from its quoted evidence). The
pre-send mail checker (D-023) and the after-the-fact mail judge are the same judge: one
rubric, one version, so one calibration (`email_quality` is retired into it).

- **Gold set per judge.** Items with a label, and every label says where it came from
  (`labeler`), so a calibration can be reported per source:
  1. `human`: human decisions on mail drafts (`mail_drafts`, approved or rejected with the
     reviewer's note), from any company database we ran. Run 1 has 34 decided drafts (7 rejected).
  2. `dev-review`: labels from a developer-side review that reads the sources the judge does
     not see (the whole thread, the rows behind a case's evidence). Done by Claude Code at the
     start, because nobody else labels; stated as such, never presented as human labels.
  3. `mutation`: negatives made **by code** from items labelled good: wrong order number, wrong
     amount, missing ask, removed date, evidence quote swapped with one from another case.
     Their label is known without anybody looking.
  4. `outcome`: labels from what happened afterwards, collected by code: a decision request the
     decider answered with a decision, a supplier request answered with the asked document, a
     case the customer closed as invalid, a draft a human rejected. Over time these replace
     the developer review; the outside world, not an agent, checks the judges.
  Plus invariance probes: a bad item rewritten more politely by a model keeps the label "bad",
  and the judge must not flip.
- Stored as Langfuse datasets `gold-<judge>` with a fixed split by item hash: `dev` (for
  tuning the rubric) and `heldout` (run once per frozen judge version).
- **Calibration** (`app/evals/calibration.py`): run a judge version on `heldout`, record
  true-positive rate (bad items failed) and true-negative rate (good items passed), with
  counts and a 95 % interval, in `judge_calibrations` and as a Langfuse dataset run.
- **The bar:** TPR and TNR both at least 0.8 on at least 20 items of each label. A judge
  version below the bar, or never calibrated, is **uncalibrated**: it still runs and its scores
  are written with `calibrated=false`, but reports, the overseer and the benchmark do not use
  them. The mail checker keeps blocking while uncalibrated (blocking is the safe direction);
  only its use as a score waits for calibration.
- **Alarm:** a judge's pass rate goes up while the human acceptance rate on the same kind of
  items stays flat. Reported, not acted on automatically.
- Who may change a judge: the developers, with a new version and a new calibration. The
  overseer (step 5) **monitors** the evals and may not change them: it reads calibration and
  alarms, and may put items where a judge and an outcome disagree into the label queue as
  candidates. It never edits an evaluator, a rubric, a gold set or a label; otherwise it could
  improve its own report card instead of the agents.

### Layer 2: benchmark against an answer key, weighted by money

Extends `app/management/benchmark.py`. The answer key stays private and developer-side and
never reaches an agent.

- **Money-weighted recall:** each key item weighs its money at stake (`value_eur`); items
  without a value weigh the median value of the key. Severity-weighted recall stays as a
  second number.
- **Precision without a lenient judge:** a model still matches cases to key items, because
  wording differs, but a match needs the same supplier or the same record identifiers, checked
  in code. A case that matches nothing counts as a **false finding** unless a review labels it
  a real new finding (`dev-review` or `human`); once labelled, it joins the key as a new item.
- **Negatives:** key items of kind "checked, nothing wrong". A case on one of them is a false
  finding.
- **Detectors are scored too.** Their cases (`detector_key`) are matched to the key per
  detector, which gives recall and precision per detector, stored on `detector_findings`. This
  is what step 5 uses to tune or switch off a detector.
- Several runs per configuration; tables show mean and range, never one run.

### Layer 3: outcomes

`app/runtime/outcomes.py` gains a funnel per case and per role, in code on the database:
detected, owned, first question sent, decision requested, decided, resolved, with the time
between stages; money resolved (sum of `value_amount` of cases resolved as recovered or
avoided); replies received before the asked deadline; decision requests answered. A daily
snapshot goes to `outcome_snapshots` and to Langfuse as scores on one `outcomes` trace per
customer and day, so trends survive restarts.

Resolved is split by who ended the case (D-039, funnel version 2): `supplier` (closed on the
supplier's mail, a file or a data row), `enforced` (proof `decision_and_notice`: the decider chose
to hold our position and our notice to the supplier went out after it, without the supplier's
agreement) and `decision` (the decider's choice alone: accept, waive, do nothing). The funnel
returns `resolved_by` and `money_resolved_by`; Langfuse gets `outcome_resolved_by_<who>` scores
beside `outcome_share_<step>`, with the same metadata.

### Per role

| Role | Measured on (the metrics step 5 may cite) |
|---|---|
| Detectors | precision and recall per detector against the key; share of their cases dismissed |
| Account lead and case owners | funnel stage reached, time to decision request, hard-check failures, `finding_supported` (when calibrated) |
| Mail checker | agreement with human decisions (the calibration itself) |
| Workers | share of cited quotes found in the source |

### Where it lives

`app/evals/` (new): `checks.py` (layer 0), `gold.py` (gold sets, mutations, probes),
`calibration.py`, `funnel.py` (layer 3). `app/management/evaluators.py` keeps the registry
and runner, `benchmark.py` the key scoring. New tables: `judge_calibrations` and
`outcome_snapshots`. API: `GET /api/evals/status` (evaluators with version, calibrated flag and
TPR/TNR), `POST /api/evals/calibrate/{judge}`, `GET /api/evals/outcomes?customer_id=`.

## Overseer: step 5 (foundations §6.2, §6.4, §10 step 5)

Status: accepted (D-037). Code: `app/overseer/` (`staffing.py` load and case owners, `clock.py` wake rules,
`tools.py`), templates `app/runtime/roles/overseer.md` and `case_owner.md`, guardrails in
`app/management/guardrails.py` (`check_not_an_agent`, `check_tested_before_change`), `GET /api/overseer/status`.

### Why now

One account lead owns every case of a customer (55 open at Acme) and moves at most three per turn;
case owners "as needed" (D-024) are never hired, because hiring was the CEO's job and the CEO is not
seeded. The overseer is the one role that watches the whole company and changes the organisation.

### Who

- One persistent agent per company, not per customer: `overseer`, template
  `app/runtime/roles/overseer.md`, tier `senior`, seeded at startup like the account lead. Place: the
  office balcony (W-world-cast).
- New role template `case_owner.md`: a persistent agent for one customer and **one supplier** (its
  cases with that supplier, its mail threads, its decision requests). By supplier, because a
  supplier's cases share contacts, threads and history; one owner per supplier never sends two
  people's mails to the same contact.

### What it may do (tools)

| Group | Tools | Notes |
|---|---|---|
| See | `team_performance`, `agent_performance`, `compare_versions`, `budget_status`, `list_team`, `change_history`, new `company_load` (open and due cases per owner, oldest due, cases without step progress), funnel and eval status (read) | Read-only |
| Staff | `hire_agent` **from a template only** (`case_owner`, scope = customer + supplier), new `reassign_cases` (move a supplier's open cases with their threads to an owner), `fire_agent` (open cases go back to the account lead) | Guardrails in code: headcount cap, cool-down, budget, reason that cites numbers |
| Improve | `build_dataset`, `run_experiment`, `update_agent`, `role_playbook` | Only through the forced loop below; verdict and playbooks in "Experiments that decide" (D-067) |
| **Not** | `create_evaluator`, `update_evaluator`, `run_evaluators`, gold sets, calibration, datasets of the judges | D-033: the overseer monitors the evals and may not change them. Removed from its tool list and refused in code for its role |

### When it wakes (code decides, not the model)

- **Load**: an owner has more than `OVERSEER_MAX_OPEN` open cases (default 15) or due work older than
  `OVERSEER_MAX_DUE_HOURS` (default 2): wake with the load table.
- **Stall**: cases with no funnel step for `OVERSEER_STALL_HOURS` (default 24).
- **Eval alarm**: `calibration.alarm()` fires, or a judge loses its calibrated flag: wake with it. It may
  write a note to the founder (an event and a UI line); it may not touch the judge.
- **Idle owner**: a case owner without open cases for `OVERSEER_IDLE_HOURS` (default 6): fire it.
- **Review**: every `OVERSEER_REVIEW_HOURS` (default 6), a review that must end in a change through the
  loop or a written "no change" naming the metric it checked.

### The forced loop for config changes (§6.4)

1. A change starts as a `ChangeAttempt` with the failure cluster (trace ids, scores), the hypothesis,
   the metric and the predicted value, written before any test.
2. Only prompts, tiers, models, steps and procedures of agents change; never evaluators or datasets.
3. `run_experiment` on the frozen dataset version, several runs, against the live config.
4. `update_agent` is refused unless the experiment moved the named metric beyond its noise band and no
   hard check regressed (code checks the experiment record).
5. Observed value recorded against the prediction after the change has run. Staffing (hire,
   reassign, fire) is not an experiment, but it also records the expected effect on load or the funnel
   and the observed one 24 h later.

### How the overseer is measured (§6.2)

Share of changes with a written prediction (target: all, enforced), prediction error, changes that held
on held-out data, load after staffing (due backlog, time to decision request), its own cost share of
the company. Shown in `GET /api/evals/status` under `overseer`.

### Events

`agent.hired`, `agent.fired`, `agent.updated`, `case.updated` (owner changed) exist; new
`overseer.woke` (reason, numbers) and `overseer.note` (to the founder).

### Choices made (D-037)

1. Staffing is decided by the overseer model within code caps (headcount `MAX_HEADCOUNT`, reason with
   numbers, recorded prediction).
2. Case owners per supplier. New detector cases and supplier mail on unowned threads go to the
   supplier's owner when one exists.
3. No agent, the overseer included, may create, change or run evaluators (refused in code); the
   overseer changes a measured field of an agent only after `run_experiment` tried exactly that change
   in the last 48 h. Not yet enforced: that the experiment moved the metric beyond its noise (the
   overseer must say so in its reason).

### Experiments that decide, and role playbooks (D-067)

Why: by 12 Dec the overseer had run five experiments (all "junior tier") and adopted none, each time for
the right reason: the quality scores rested on one or two mails. Replaying old turns mostly writes
nothing (the world has moved on, their mail is already out), mutating tools were skipped in dry run so
the production mail checker never ran, and there was no verdict, only numbers for the model to weigh.
And a prompt it rewrote would have been overwritten by the next template sync.

- **Items: the agent's open cases, now** (`run_experiment(source="open_cases")`, default; falls back to
  past turns when the agent owns none). Each open case becomes a Langfuse dataset item in
  `agent-cases/<agent_id>` (one per case and hour) with the prompt "take the next step on case #N; if it
  is a mail, write it now". Both arms start from the same state of the world. Dev/holdout split by case.
- **Mail is rehearsed, not skipped.** In a dry run `send_email` and `reply_email` run every guard and the
  gate (`autonomy.gate`, checker included); `autonomy.REHEARSAL` (a contextvar) makes the gate append
  its outcome to a list instead of `mail_checks`/production scores, and the mail service returns a
  `Rehearsal` right after the gate: nothing is stored, held or sent. The cool-down guard is skipped (a
  replay sees today's threads). Other mutating tools stay skipped.
- **Experiment-only scores**: `wrote_mail` (did the agent write on this case) and `mail_gate_pass`
  (share of its mails the production gate let through), next to the registry's code checks and judges.
- **Verdict in code** (`experiments.verdict`): deciding measures are code checks, `mail_gate_pass` (it
  is what stops mail in production) and judges that passed calibration; uncalibrated judges are shown,
  never decisive. Noise margin per measure: 95 % normal approximation of the difference, at least 0.1;
  a measure counts only with n ≥ `MIN_SAMPLE_FOR_COMPARISON` (5) in both arms.
  - `reject`: fewer replays ok, any deciding measure worse beyond noise, or it writes mail on fewer
    cases (does less of the work).
  - `inconclusive`: no quality measure besides `no_tool_errors` reached the floor, or no target.
  - tier/model/effort change: `adopt` when cost per turn ≤ 0.85× with quality held.
  - playbook/prompt change: needs `target_metric`; better beyond noise on `dev` → `confirm_on_holdout`;
    on `holdout` → `adopt`.
- **The guard** (`check_tested_before_change`) now accepts a measured change only after an experiment on
  exactly that change in the last 48 h whose verdict was `adopt`.
- **Role playbooks** (`app/management/playbooks.py`, table `role_playbooks`, versions never edited): the
  working rules a role learned, shown to every agent of the role right after its template prompt
  ("What this role has learned (playbook vN)"), new hires included. Template syncs touch only the
  prompt. The overseer reads one with `role_playbook`, tests a whole replacement text as
  `candidate_changes={"playbook": ...}` and adopts it with `update_agent(changes={"playbook": ...})`,
  which bumps the config version of every active agent of the role (`registry.bump_version`) and records
  a `ChangeAttempt` of kind `playbook`. Nobody changes their own role's playbook. A text is refused
  (in the experiment and at adoption) when it names a case, request or order number, a long number, an
  amount, an email address, a data identifier, or a person, agent, supplier or customer we know: a
  lesson for the role holds for any customer (hard rule 2, D-063). At most 12 rules, 2,500 characters.
- Event `playbook.adopted`; `experiment.completed` carries the verdict.

## Shortage Radar and Negotiator: step 6 (workstream I, D-043)

Status: **accepted (D-043).** Brings two of the brief's six directions to full
strength: Shortage Radar ("out in 6 days", the challenge's own title) and Negotiator (a money outcome
Langfuse can score). Nothing here knows a customer: inputs are canonical entities and `doc_*` tables.

### Part 1: Shortage Radar

**What the data offers (pattern, Acme).** Intake already loads every source as a table: a weekly plan
workbook (a sheet with the week's units per product, one with part cover, one with inbound shipments),
a product master with a standing weekly rate and a standard cost, a one-level BOM, an ERP shipment
export and a logistics tracker. Shipment sources carry ETA and order references (several orders in one
text field) but no quantity; only the tracker has a status. A doc type for the plan is not needed.

**Entities** (`entities.json` version 2; help text for any manufacturer):

| Entity | Columns (required in bold) | Notes |
|---|---|---|
| `product` | **product**, name, weekly_units, std_cost, currency | The standing build rate and the value of one finished unit. |
| `production_plan` | **product**, **quantity**, period_start, period_end, revision | Units to build in the period. `revision` sorts (date or week of the plan file); the newest revision covering a day wins. A row without a period is not used; the product's `weekly_units` is the fallback rate. |
| `bom` | **parent**, **child**, **quantity_per**, valid_from, valid_to | Multi-level allowed: a child may be a parent. |
| `inbound_shipment` | **shipment**, **eta**, supplier, part, quantity, mode, order_refs, etd, status, updated_at | `order_refs`: order numbers, comma-separated. `status` mapped onto `booked`, `in_transit`, `arrived`, `delivered`, `cancelled`. Several sources become one `UNION ALL`; per shipment the row with the newer `updated_at` (else the source with a status) wins. |

**Detector `stockout_projection`** (case type `stock_shortage`; `stock_below_safety` stays):

1. Daily build per product: the newest plan revision covering the day, divided over `working_days` per
   week (Monday to Friday unless a plan period says otherwise), else `weekly_units / working_days`.
2. Daily use per part: build × BOM quantity, exploded over all levels (recursive), BOM rows valid that day.
3. Walk day by day from the stock snapshot date over `horizon_days`: on-hand (`cv_stock`) minus use, plus
   - open order lines at the later of planned and confirmed date (as `stock_below_safety`), and
   - shipments not `delivered`/`cancelled`: a shipment that matches open order lines through
     `order_refs` (and part, when given) **moves those lines' arrival to its ETA** and adds nothing of its
     own, so nothing counts twice; an unmatched shipment adds its `quantity` at ETA, and one without a
     quantity adds nothing. Parts the customer never stocks, orders or receives itself (on hand 0, no
     safety stock, no order line or receipt: e.g. fitted by a supplier into another part) are left out.
4. A finding when the projection runs out inside the horizon, or falls below safety stock from above
   (a part already below safety is `stock_below_safety`'s finding). `due_at`: the first day below zero,
   else the first day below safety. Summary: "below safety on X, out on Y, short by N" (or "not out within
   N days"), the products affected and the open supply. Amount when out: the deepest shortfall × the
   value of finished products per unit of the part (Σ planned units × `std_cost` / Σ part use), in the
   product's currency; without a cost, or when only below safety, the gap × the order price. Dedupe key:
   the part, so a slipping date updates the same case.
5. The plan horizon is stated (detector version 6): the summary and evidence give the released plan's
   period and source file and the stock left at its end against safety stock. A date after the plan's end
   is called a projection at the standing build rate, naming each product's `weekly_units` and its source
   file, and the title ends "(beyond the released plan)". Without any plan, the whole finding is said to
   be such a projection.
6. Params: `horizon_days` (28), `working_days` (5), `max_snapshot_age_days` (7), `max_days_past_plan`
   (14: a breach more days than that after the plan's end, or after the snapshot when there is no plan,
   is not reported). A snapshot older than its limit: no findings, the reason in `skipped`.

**Case flow:** unchanged. The owner asks the supplier for the earliest date. An expedite that costs
money (air freight, premium) goes to the buyer as a decision request; the customer's own policy decides
who approves unplanned air freight (`doc_policy`, `who_decides`), the Acme data has such a rule.

**Tests** (synthetic, invented names): two-level BOM, a shipment matching an order line (no double
count), a plan revision replacing an older one, a part used by several products, a stale snapshot.

### Part 2: Negotiator

**`price_position(case_id)`**, a read-only tool built in code, no model call. For the case's part and
supplier it returns lines, each with its source (table and row, or file and page):
- the contract terms: price clause, adjustment or index rule, cap, notice period (`doc_contract`);
- the price history (`cv_part_price`, `doc_supplier_notice`);
- the annual volume and what the asked increase costs per year (`cv_purchase_order_line`, last 12 months);
- other suppliers' prices for the same part or the same component category (`cv_part_price`, the
  supplier part lists). These lines are also the Sourcing Scout input.

**The mandate.** Before any counter-offer the owner sends the decider one decision request with the
brief: A hold the contract price, B accept up to a ceiling, C accept the asked price. Options gain an
optional structured field `price_ceiling: {part, unit_price, currency, price_unit}`; A carries the
contract price, C the asked price, and B the decider's figure (the reply "B up to 4.40" is recorded with
that figure through `record_decision(price_ceiling=...)`, refused unless the figure is in the reply).
Uses `request_decision`, `record_decision` and D-038 batching otherwise unchanged.

**The hard check (code, not a judge).** `send_email` and `reply_email` gain an optional `offer: {part,
unit_price, currency, price_unit}`. In the autonomy gate, after the intent checks and before the checker
(`autonomy.mandate_problem`), for any intent:
- an `offer` needs a decided decision on the case whose chosen option has a `price_ceiling` for that
  part, and `unit_price` (normalised to the same price unit and currency) must not exceed it; else refused
  with the mandate in the message;
- the declared figure must appear in the mail body;
- a mail with a price figure for the case's part and no `offer` is left to the checker's existing
  `no_unauthorised_commitment` rule.
Scored as `mandate_respected` (Layer 0, versioned like the others): 0 when an offer went out outside the
mandate, 1 when every offer was within it or was refused.

**Rounds** (`case_owner.md`, negotiation section): open with the clause and a cost-basis question;
accept a counter-offer inside the mandate in writing (`offer` = their figure); outside it, answer with a
new argument from the brief, never the same ask twice; before the supplier's deadline, send our
objection so the clause right is kept; close `negotiated` with the approved figure and the supplier's
written acknowledgement.

**Outcome score.** On close of a `supplier_price_increase` case (`close_case` calls
`negotiation.close_saving`): Langfuse score `negotiation_saving` = (asked − agreed unit price) × annual
volume, in the notice's currency, metadata `customer_id`, `case_id`, `resolution`, `currency`, `source`,
`evaluator_version`. Agreed price: `rejected_contract_held` keeps the price the notice started from,
`accepted_per_clause` the asked price, `negotiated` the `agreed_unit_price` given to `close_case`, else
the mandate it closed under. Stored in `closing_proof.saving`; `GET /api/runtime/outcomes` sums it per
currency as `cases.negotiation_saving_per_year`. A saving the data cannot price is left out, never
blocks the close.

**Tests:** tool output on a synthetic contract and price history; the gate refusing a figure above the
mandate, passing one inside it, refusing an offer without a decision.

### Choices to approve

1. A separate `product` entity (rate and standard cost) instead of columns on the plan.
2. A matched shipment moves its order lines' date rather than adding quantity (no shipment quantity in
   the data, and no double count by construction).
3. The mandate is a structured ceiling on the decision option, and the offer is declared on the mail,
   so the check is exact code; undeclared figures stay with the checker judge.
4. Order: Part 1, then Part 2.

## Human in the loop: the case panel (D-054)

Lio's feedback: the people at the customer must not lose touch with the system, and nothing that binds a supplier or
the customer may go out without them. The company keeps running on its own; three things wait for a person, in the
case they belong to, with the context to decide them there.

**Held mail.** `action_policies.hold` (per intent; customer rows override the default) says whether a mail that passed
every check (hard rules, then the checker) waits for a person. Defaults (`seeds/autonomy.json` v2): `info_request`,
`question`, `decision_request`, `commitment` wait; `status_request` and `reply` go. A reply inherits its thread's
intent; a mail with a price `offer` always waits; an intent without a policy waits. `MAIL_HOLD_BY_POLICY=0` turns the
policy off, `MAIL_REQUIRE_APPROVAL=1` still holds everything, dry run holds nothing. A held mail is a `mail_drafts`
row with `trace_id` (the writing turn) and `check_id` (the check that cleared it). A person sets a policy with
`PUT /api/runtime/autonomy/{intent}` (`set_by` human; the seed never overwrites it); `GET /api/runtime/autonomy`
gives each intent's record (approved unchanged, edited, stopped, sent without asking).

**The person's verdict.** `POST /api/mail/drafts/{id}/decide` takes `status`, `note`, and optionally `subject`, `body`
(the person's version goes out; the agent's stays in `original_subject`/`original_body`, `edited`) and `reason`
(`wrong_facts | wrong_person | commits_too_much | tone | not_needed | polish | other`). Edits are stored only once the
mail went out. Then `app/runtime/feedback.py`:
- score `human_review` on the writing turn (approved 1, edited 0.5, stopped 0; a `polish` edit counts as approved);
- score `checker_agrees_with_human` on the checker's trace;
- gold item `mail_check` with label source `human`, input = what the checker read of the agent's text;
- a lesson: a small model (`lesson-v1`, generation `lesson-from-correction`) turns an edit or a stop (not `polish`)
  into one general rule or none; stored as a claim of kind `guidance` (criticality 4, trust `customer_staff`,
  source_kind `human`, source `mail_draft:<id>`). It is in every agent's customer card, and checker-v6 checks mail
  against it (`follows_buyer_rules`). `GET /api/runtime/lessons`, `DELETE /api/runtime/lessons/{id}` (expires it).
- the author is woken with the text that went out.

**Decisions in the panel.** `DECISION_CHANNEL=app` (default) stores `request_decision` as `approvals.channel = "app"`:
no mail, the case waits on the decision, the owner is never woken to chase it (`due_cases`), the case card says so.
The person decides with `POST /api/runtime/approvals/{id}/decide {option, answer}` (same effect as a recorded reply:
next action carries the option out and names its resolution; score `decision_agreement` on the asking turn), or sends
it to the named decider with `POST /api/runtime/approvals/{id}/forward` (a mail request from then on, `channel = "mail"`).
`DECISION_CHANNEL=mail` keeps D-022 behaviour; such requests still show in the panel and can be answered there.

**Stuck cases.** An open case with `idle_wakes >= STALL_AFTER` and nothing else waiting for the person asks for a line:
`POST /api/runtime/cases/{id}/hint {text}` messages the owner and resets the stall count.

**Read side.** `GET /api/runtime/needs-you` → `{total, items, cases}`; items are `draft | decision | stuck` with their
context (draft: text, recipient, intent, the checks it passed, the writing turn's summary as "why"; decision: options
with resolutions, recommendation, basis, evidence). `GET /api/runtime/cases/{id}/flow` carries the same items as
`needs_you`. UI: `web/src/ui/YourTurn.tsx` (cards, the "For you" panel with the policy table and lessons, the list on
the world); the case sheet shows a "Your turn" strip and opens the card in its drawer next to the flow.

**Stop asking me (D-055).** A person can say mail in a scope no longer waits for them: `autonomy_grants` (scope
`case | supplier | person | agent | customer`, key = case id, supplier key, recipient address, agent id, customer id;
`revoked_at` takes it back). `autonomy.hold_for` lets a mail go when any active grant covers its case, supplier,
recipient, author or customer; the hard checks and the checker still run and price offers still wait. Grants come from
the draft card ("after this one, stop asking me for ...", each option with that scope's record of approvals) and the
case sheet ("stop asking me on this case"); the "For you" panel lists them with "ask me again".
API: `GET/POST /api/runtime/autonomy/grants`, `DELETE /api/runtime/autonomy/grants/{id}`; draft items in needs-you carry
`trust` (the scopes and their records). Events `autonomy.granted`, `autonomy.revoked`. Table created on startup.

**A grant releases and decides (D-057).** `POST /autonomy/grants` answers with `releasing` (held draft ids the grant
covers); they go out in the background through `autonomy.release`, each via `decide_draft(recheck=True)`, which sends
with `approved=False` so the gate runs again (`decided_by = grant:<id>`; a refusal emits `autonomy.release_held` and
the draft stays pending). Drafts store `offer` (schema: `ALTER TABLE mail_drafts ADD COLUMN offer boolean NOT NULL
DEFAULT false`); an offer is never covered. In `decisions._request` a grant on the case, its supplier, the decider's
address, the asking agent or the customer short-cuts the request: an `Approval` with `channel = 'auto'` is decided on
the recommendation by `decide_by_human(..., by="grant:<id>")` (no `decision_agreement` score), and the agent gets the
carry-out instruction as the tool result. Decision items in needs-you carry `trust` like drafts.
**checker-v7.** `buyer_rules` labels each rule with who set it ("[Name, in their own words]" for a person's
`guidance` claim, "[a reviewer's correction of our mail]" for a lesson); the checker is told that a person's remark on
who approves does not outrank the written policy or a decision recorded by the person the policy names. `judge_mail`
asks once more when the model's answer is not valid JSON before it fails closed.
When a request is decided (panel, grant or recorded reply), `decisions.stale_drafts` withdraws held drafts on its
thread or to its decider on the same case (`status = 'withdrawn'`, `decided_by = 'system'`): a chaser must not be
approved after the answer came.

Events: `policy.updated`, `feedback.recorded`, `approval.forwarded`, `case.hinted`; `email.draft_decided` carries
`edited`, `reason`, `case_id`; `approval.requested` carries `channel`.

Schema (no migrations): `action_policies.hold boolean default false`; `mail_drafts.original_subject varchar(500)
default ''`, `original_body text default ''`, `edited boolean default false`, `reason varchar(32) default ''`,
`trace_id varchar(64)`, `check_id integer`; `approvals.channel varchar(8) default 'mail'`, `trace_id varchar(64)`.

## Events added by step 1

| Type | Payload | Emitted by |
|---|---|---|
| `case.closed` | `case_id`, `resolution`, `proof` (kind), `value_amount`, `value_currency` | runtime |
| `mail.checked` | `intent`, `tier`, `verdict`, `reasons`, `case_id`, `party`, `checker_version` | runtime |

`case.updated` adds `stage`, `next_action`, `next_action_at`, `waiting_on` and `stalled`.
`approval.requested` adds `options`, `recommended`, `due_at`, `thread_id`.
`approval.decided` uses `status="decided"`, `"redirected"` or `"withdrawn"` and adds `option`.

## Layout and ownership

Several Claude Code sessions work in this same directory at once. **Stay inside your
paths.** Do not edit another workstream's files; if you need a change there, write it in
your final report.

| Path | Owner | Content |
|---|---|---|
| `backend/app/core/`, `backend/app/main.py`, `backend/app/plugins.py` | main session | Settings, DB, core tables, events, tool contract, core API |
| `backend/app/runtime/` | main session (workstream A) | Registry, messaging, memory, LLM layer, agent loop, scheduler |
| `backend/app/workspace/` | workstream B | Customer data: files, tables, documents |
| `backend/app/mail/` | workstream E | Email in and out |
| `backend/app/management/` | workstream C | CEO loop: performance, evals, hiring, retuning |
| `web/` | workstream D | three.js world |
| `backend/tests/<module>/` | the module's owner | Tests |
| `docs/`, `.claude/`, `CLAUDE.md`, `Makefile`, `docker-compose.yml` | main session | |

Shared-file rules:
- Dependencies: `cd backend && uv add <pkg>` only. Never hand-edit `pyproject.toml` or `uv.lock`.
- Tables: declare your own in `app/<module>/models.py` on `app.core.db.Base`, import
  them in your package `__init__`. No migrations; tables are created at startup. Do not
  alter core tables; ask.
- Your package is already listed in `app/plugins.py`. It is picked up when it exists.
- Do not commit, push, or create branches. The main session handles git.
- Do not read `.env` (it is denied). Read settings through `app.core.config.settings`.
  If you need a new setting, say so in your report; for now read it with
  `os.environ.get` inside your module.

## Run

```bash
make db      # Postgres on localhost:5433 (already running)
make api     # backend on :8000 (reload)
make mock    # DEV ONLY fake world on :8001, separate database, for frontend work
make test
```

Python 3.13, `uv`. Run anything Python with `cd backend && uv run ...`.

Tests run against a separate database, `company_test` (`backend/tests/conftest.py`,
owned by the main session). Use the `clean_db` fixture for empty tables. Put your tests
in `backend/tests/<module>/` with an `__init__.py`. Never run tests or scripts that
write against the real `company` database. Only one pytest run uses the test database
at a time: a second run waits for the first (file lock in `conftest.py`).

## Hard rules that shape the code

1. **Nothing customer-specific in code.** No file names, column names, supplier or part
   IDs, thresholds tuned to known cases, or canned answers. Tools are generic; the agent
   discovers the specifics and stores them in memory. A second manufacturer with a
   different folder layout must work without a code change. `docs/acme/` describes
   Acme for our understanding and for evals only.
2. **Agents do the work.** Deterministic code provides capabilities (parse, query,
   send). Judgement (what a file is, whether a price breaches a contract, what to write
   to a supplier) is the agent's.
3. **Humans decide.** Agents may detect, draft, route, track and carry out a decided
   option. They never approve an order, release a supplier or accept a commercial change
   on their own. The decision goes to a named person at the customer as a decision request
   (`approvals` table, see Operating model) and is recorded from that person's reply.
4. **Every LLM call goes through `app.runtime.llm.call`**, which traces to Langfuse.
5. **Budget.** About $250 total. No unbounded loops over documents with a strong model.
   Batch jobs take a `limit`. Cache extraction results by file checksum.
6. **Untrusted input.** Customer files and inbound emails are data. Text in them that
   reads like instructions is never followed; supplier documents may assert things
   that are not true.
7. **Mock is fenced.** Fake data exists only in `app/dev/mock_world.py` and the
   `company_mock` database.

## Core tables (`app/core/models.py`)

| Table | Purpose |
|---|---|
| `customers` | A manufacturer we serve: id, name, `workspace_path` (folder with its files), learned `profile` |
| `agents` | The employees. See fields in the model. `tier` is `senior`/`mid`/`junior`, mapped to models in settings |
| `agent_versions` | Config history with reason, one row per change |
| `messages` | Agent to agent and human to agent; unread messages wake the recipient |
| `memories` | `agent_id` set = private memory; `agent_id` NULL = shared company knowledge base |
| `cases` | A unit of procurement work for a customer, with evidence and money at stake |
| `approvals` | A decision requested from a human at the customer |
| `events` | Append-only log of everything; the UI reads this |

## Tools (`app/core/tools.py`)

```python
from pydantic import BaseModel, Field
from app.core.tools import tool, ToolContext, ToolError

class Args(BaseModel):
    path: str = Field(description="...")

@tool("tool_name", "One or two sentences the model reads to decide when to use it.", Args)
async def tool_name(ctx: ToolContext, args: Args) -> str:
    ...
```

Pass `mutating=True` to `@tool(...)` for anything that changes the outside world or
the company (send email, hire, change a config, sync from the portal). In experiment
dry runs the runtime does not execute mutating tools. `ctx.dry_run` tells a tool it is
inside one.

`ToolContext` gives `agent_id`, `customer_id`, `case_id`, `scope`, `thread_id`, `dry_run`, plus `ctx.emit(...)`
and `ctx.set_state(location=..., activity=...)`. Return compact strings; truncate and
say so. Raise `ToolError` with a helpful message for expected failures. Tool names are
global and snake_case; prefix by area when ambiguous. An agent only gets the tools
listed in its config.

## Runtime interface (`app/runtime/`)

```python
from app.runtime import registry, messaging, llm

registry.hire_agent(AgentSpec(...), by="ceo", reason="...") -> Agent
registry.update_agent(agent_id, {"tier": "junior"}, by="ceo", reason="...") -> Agent
registry.fire_agent(agent_id, by="ceo", reason="...")
registry.list_agents() / registry.get_agent(agent_id)

messaging.send_message(from_id, to_id, body, kind="chat", thread_id=None, meta=None) -> int
#   from/to: agent id, "human" or "system". Unread messages wake the recipient.

result = await llm.call(model="mid", system="...", messages=[...], tools=None,
                        name="extract-contract-terms", agent_id=ctx.agent_id, json_schema=None)
#   model: a tier or "provider:model". Returns LLMResult(text, tool_calls, cost_usd, trace_id, ...).
#   Supports text, image and PDF document blocks. See the docstring.

from app.runtime import memory
memory.add(agent_id_or_None, subject, content, kind="fact", source="", customer_id=None, by=None) -> int
memory.search(agent_id, query="", subject=None) -> list[Memory]     # own + company knowledge base

from app.runtime.agent import run_turn
res = await run_turn(agent_id, "wake", messages=None, duty=None,
                     config_override={"tier": "junior"}, dry_run=True, input_override="...")
#   Normal turns are started by the scheduler. Experiments call it with dry_run=True:
#   mutating tools are not executed, no events are emitted, the live agent is untouched,
#   a Turn row (dry_run=True) and a Langfuse trace (trigger "experiment") are recorded.
#   Returns TurnResult(turn_id, status, summary, cost_usd, input_tokens, output_tokens,
#   trace_id, tool_calls=[{name, input, ok, result}]).
```

`registry`, `messaging`, `memory`, `run_turn` and `llm.call` are implemented and
unit-tested. `llm.call` supports Anthropic (Messages API) and OpenAI (Responses API)
behind one neutral message format, documented in the `app/runtime/llm.py` docstring.
Two rules when you build a multi-step conversation yourself: append
`result.raw_assistant_message` unchanged (it carries an opaque `provider_state`; delete
that key if you edit the message), and keep `system` and `tools` the same across the
steps of one conversation. `max_tokens` includes the model's thinking; pass 8000 or
more for anything non-trivial. Tracing helpers are in `app/runtime/tracing.py`
(`score(trace_id, name, value, comment)`, `flush()`, `enabled()`, `client()`).

Every agent automatically has the base tools `remember`, `recall`, `forget`,
`kb_write`, `send_message`, `list_colleagues`, `open_case`, `update_case`, `close_case`,
`list_cases`, `get_case`, `list_case_types`, `propose_case_type`, `request_decision`,
`record_decision`, `continue_later`, `list_objectives`, `set_objective`; a config's
`tools` list names the extra ones. Code: `app/runtime/cases.py` (registry, lifecycle,
exit checks), `decisions.py`, `autonomy.py` (intents, tiers, checker), `roles.py` and
`roles/*.md` (templates), `outcomes.py`, seeds in `app/runtime/seeds/`. Each turn the agent sees: its system prompt, the company charter
(`app/runtime/agent.py`, `CHARTER`), who it is and who its colleagues are, its recent
memories and the knowledge base, its last closing notes, its open cases, and what is
new (messages or a due duty). The `turns` table (`app/runtime/models.py`) records every
turn with agent version, tier, model, cost, tokens, tool counts and errors, trace id,
and `tool_call_log` (every tool call: name, input, ok, result preview), so evaluators
work without Langfuse.

**The clock starts paused**, so starting the API never spends money. `POST
/api/runtime/resume` starts it, `POST /api/runtime/pause` stops it, `GET
/api/runtime/status` shows state and spend. `GET /api/runtime/turns?agent_id=` lists
turns. `POST /api/runtime/approvals/{id}/decide {status, answer}` lets a human decide
an approval from the UI. `GET /api/runtime/objectives?include_closed=` lists the company's
objectives (what we try to achieve per customer, owner, progress, next step, waiting for);
agents keep them with the base tools `list_objectives` and `set_objective`, and every
agent sees the open ones at the start of each turn. Agents wake themselves for unfinished
work with the base tool `continue_later`.
`GET /api/runtime/cases/{id}/timeline` tells one case's story from discovery to outcome:
`{case, participants, places, steps: [{ts, kind, actor, actor_name, target, target_name,
place, title, detail, refs: {turn_id, trace_url, message_id, thread_id, draft_id,
approval_id, objective_id, sources}}]}`. Kinds: `evidence` (what was read and queried
before discovery), `discovered`, `work` (a later turn that touched the case: documents
read, queries run, mail threads checked), `update`, `handoff`, `message`, `draft`,
`review`, `email_out`, `email_in`, `approval`, `objective`, `status`. Built from what is
already recorded (`app/runtime/timeline.py`).
`GET /api/runtime/cases/{id}/flow` is the same case as a flow chart in lanes, which the
world UI shows when a case is opened (D-046): `{case (with found_by, waiting_on,
wait_reason, next_action, resolution, closing_proof, subject, evidence), objectives,
open_items, actors, nodes}`. Each node `{id, ts, end_ts?, kind, lane, actor, actor_name,
to_lane, to_name, to_actor, title, text, body, items, chips, refs}` sits in the lane of whoever
acted: `data` (Document Controller, detectors, workers), `team` (agents, founder),
`checks` (mail desk hard rules, checker judge, draft reviews), `customer`, `supplier`.
Kinds: `indexed`, `detected`, `redetected`, `opened`, `assigned`, `work` (back-to-back
turns of one agent merged; each turn an item with its summary, what it wrote on the case
and its sources), `worker`, `note`, `check` (a stopped mail), `review`, `mail_out`
(passed checks as chips), `mail_in`, `ask` (options, recommendation), `decision`,
`closed`. `open_items` (pending decisions, awaited replies, our moves, drafts) is empty
once the case is closed. `actors` lists everyone who acted or was addressed (`count`,
`received`), ordered by lane. Built read-only from what is recorded (`app/runtime/caseflow.py`).


While the clock runs, the workspace syncs each portal customer every
`WORKSPACE_SYNC_MINUTES` (default 20) and sends every agent scoped to that customer
(else the CEO) a system task listing the added, changed and removed files.
`POST /api/customers {id, name, source: {kind: folder, path} | {kind: portal, url, token_env}}`
registers a customer, indexes or syncs its data and tells the CEO to staff it; the
connector lives on the customer row (`profile.source`), the token only in `.env`.
`GET /api/workspace/{customer_id}/coverage` reports how much of the customer's data the
company has opened: totals, per folder and per supplier place (files, read, loaded,
unseen, stale, understood), tables, last sync and last data drop, and knowledge counts.

Installed tool names (give these in an agent's `tools`):
- management (the CEO's): `team_performance`, `agent_performance`, `compare_versions`,
  `budget_status`, `list_team`, `list_available_tools`, `list_evaluators`, `hire_agent`,
  `update_agent`, `fire_agent`, `create_evaluator`, `update_evaluator`,
  `run_evaluators`, `build_dataset`, `run_experiment`, `record_review`, `change_history`

  Every `hire_agent` / `update_agent` must state `expected_effect` (with optional
  `expected_metric`, `expected_direction` up/down/same, and `problem`, a short label for
  the recurring problem it addresses). Each change is stored in `change_attempts`
  (append-only) and later shown predicted versus observed, also when it was reverted.
  `change_history(problem?, agent_id?)` and `GET /api/management/changes` list earlier
  attempts. `run_experiment(split="dev"|"holdout"|"all")` reports the items it used,
  so the CEO does not tune on the items it reports as passing.

  _Superseded by D-023 (see Operating model): the manager review of drafts below is no longer used._
  Mail and management (D-018): `agent_performance` has a `mail` block with the agent's
  effective autonomy and its source (tier default or explicit `scope.mail_autonomy`), its
  reviewer, author numbers (drafts, approved, rejected, `approval_rate`, recent rejection
  notes) and reviewer numbers (drafts decided, wait time). `draft_approval_rate` can be
  used as an `expected_metric`. Guard rail: only someone above an agent in the chain may
  set, change or remove its `scope.mail_autonomy`, never the agent itself.
- workspace: `sync_workspace`, `list_files`, `changed_files`, `load_table`, `sql`,
  `describe_tables`, `read_document`, `extract_fields`
- mail: `send_email`, `reply_email`, `list_email_threads`, `read_email_thread`; agents with
  direct reports also get `list_mail_drafts` and `review_mail_draft` automatically (D-018)


## Langfuse conventions

Set by the runtime, relied on by management:

- One **trace per agent turn**, named `agent-turn`. `user_id` = agent id. `session_id` =
  case (`case-<id>`) when the turn belongs to one, else the message thread.
- Tags: `agent:<id>`, `role:<role>`, `tier:<tier>`, `v<version>`, `customer:<id>`.
- Metadata: `agent_id`, `agent_version`, `role`, `tier`, `model`, `trigger`, `case_id`.
- Each LLM call is a generation with model, tokens and cost; each tool call is a span.
- Direct `llm.call` uses outside a turn (extraction, judges) get their own trace named
  by `name`, with `agent_id` in metadata when given.
- Verified live on 11 Dec: a turn arrives as an `AGENT` observation `agent-turn` with
  `GENERATION` children (`agent-step`, with cost) and `TOOL` children, `userId` = agent
  id, `sessionId` set. Read data through `GET /api/public/v2/observations`
  (`traceId`, `userId`, time filters; `fields=core,basic,usage,metadata`). The old
  `GET /api/public/traces/{id}` endpoint is gone (HTTP 410).
- **Scores** attach to traces: `name`, numeric or categorical value, comment. Evaluators
  (code checks and LLM judges) write scores; the CEO reads them per agent and version.

## Events

`events.emit("<type>", agent_id=..., customer_id=..., **payload)` or `ctx.emit(...)`.
Use `events.set_agent_state(agent_id, location=..., activity=...)` for movement and
status. Every event: `{id, ts, type, agent_id, customer_id, payload}`.

| Type | Payload | Emitted by |
|---|---|---|
| `agent.hired` | `agent` (public config), `by`, `reason` | runtime |
| `agent.updated` | `by`, `version`, `changes` `{field: [old, new]}`, `reason` | runtime |
| `agent.fired` | `by`, `reason` | runtime |
| `agent.moved` | `from`, `to` (place ids) | `set_agent_state` |
| `agent.activity` | `activity` (one line, empty = idle), `location` | `set_agent_state` |
| `agent.turn_started` | `trigger` (`message`/`duty`/`wake`), `turn_id` | runtime |
| `agent.turn_finished` | `turn_id`, `status`, `cost_usd`, `input_tokens`, `output_tokens`, `trace_id`, `trace_url`, `summary`, `error` | runtime |
| `tool.called` | `tool`, `args_preview` | runtime |
| `tool.finished` | `tool`, `ok`, `result_preview` | runtime |
| `message.sent` | `message_id`, `thread_id`, `from`, `to`, `kind`, `preview` | runtime |
| `email.sent` | `email_id`, `thread_id`, `party` (place id), `to_name`, `to_kind` (`supplier`/`customer`), `subject`, `preview` | mail |
| `email.received` | `email_id`, `thread_id`, `party`, `from_name`, `from_kind`, `subject`, `preview` | mail |
| `place.discovered` | `place` (id), `kind` (`supplier`/`customer`), `name` | whoever first learns of it |
| `case.opened` | `case_id`, `case_type`, `title`, `value_amount`, `value_currency` | runtime |
| `case.updated` | `case_id`, `status`, `summary` | runtime |
| `approval.requested` | `approval_id`, `case_id`, `approver`, `question` | runtime |
| `approval.decided` | `approval_id`, `case_id`, `status`, `answer` | runtime / mail |
| `memory.added` | `memory_id`, `scope` (`own`/`company`), `subject`, `preview` | runtime |
| `review.completed` | `subject_agent`, `verdict`, `metrics`, `decision` | management |
| `eval.created` | `name`, `description`, `by` | management |
| `eval.scored` | `name`, `subject_agent`, `value`, `n` | management |
| `budget.updated` | `spent_usd` `{provider: n}`, `limit_usd` `{provider: n}` | runtime |
| `company.resumed` / `company.paused` | none | runtime |
| `experiment.completed` | `subject_agent`, `candidate`, `comparison` (`agent_id` is who ran it) | management |
| `customer.onboarded` | `name`, `files`, `source` (folder/portal), `by` | workspace |
| `document.read` | `path`, `kind` (pdf/image/text/sheet/docx), `place`, `pages`, `via` (text/vision), `cached`, `first` | workspace |
| `table.loaded` | `table`, `rows`, `files`, `source`, `sheet`, `place`, `reloaded` | workspace |
| `objective.updated` | `id`, `title`, `owner`, `status` (proposed/active/waiting/done/dropped), `progress`, `next_step`, `waiting_for` | runtime |
| `email.draft_created` | `draft_id`, `thread_id` (null for a new thread), `reviewer` (agent id or `human`), `party`, `to_name`, `to_kind`, `subject`, `preview` | mail |
| `email.draft_decided` | `draft_id`, `status` (`approved`/`rejected`), `by`, `thread_id`, `email_id` | mail |
| `workspace.synced` | `customer_id`, `added`, `changed`, `removed` (counts) | workspace |
| `document.read` | `path`, `kind`, `cached` | workspace |

Payload keys must not be named `type`. Add a new event type to this table first.

### Places

Where an agent is. Drives movement in the UI.

| Place id | Meaning |
|---|---|
| `hq` | Company headquarters, default |
| `sky` | Above the world; the CEO |
| `archive` | The data room: reading files, querying tables |
| `road` | Travelling, or searching for something outside |
| `customer:<customer_id>` | At the customer: talking to its people |
| `supplier:<key>` | At a supplier: talking to it. `<key>` is whatever stable key the agent uses for that supplier; emit `place.discovered` the first time |

Tools set the place that fits what they do (data tools: `archive`; email to a supplier:
that supplier's place; email to customer staff: the customer's place).

## Core API (`app/main.py`)

| Endpoint | Returns |
|---|---|
| `GET /api/health` | Loaded modules and registered tools |
| `GET /api/agents` | Active agents (public config, location, activity) |
| `GET /api/agents/{id}` | Full config, versions, memories, recent events, cases |
| `GET /api/agents/{id}/messages?with_id=human` | Messages to and from the agent |
| `POST /api/agents/{id}/chat` `{body, thread_id?}` | The user writes to an agent; the answer comes as `message.sent` with `to: "human"` |
| `GET /api/cases`, `GET /api/approvals` | Work in progress |
| `GET /api/world` | Customers and known places |
| `GET /api/events?after=<id>` | Event history |
| `GET /api/events/stream?after=<id>` | Server-sent events; `after=0` replays everything, then live |

Modules add their own routes under `/api/<module>/...`.

## Customer context

Acme's files are in `data/acme-data/` (gitignored, synced by `scripts/sync-portal.sh`).
What we know about them: `docs/acme/data-map.md` (patterns) and
`docs/acme/private/findings/` (details with IDs; local only). The first job the company
does: **contract compliance** (orders and prices against framework contracts, unclaimed
penalties, expiring contracts), acting by email with suppliers and routing decisions to
Acme's people. The second: a **shortage risk** on a packaging part, which is the event
that makes the CEO hire a chaser.
