# Foundations: how the agent company should work

_Written Sat 12 Dec 2026 after the first run of the company and a research round. Status:
**proposal, waiting for the founder's decisions** (section 12). Nothing here is a decision
until it is in `.claude/context/decisions.md`._

This document exists so the reasoning is not lost. It records what went wrong in the first
run, the founder's directions, what research and our own data say about each, and the
design that follows. Every design choice names its evidence. Labels: **[E]** controlled or
peer-reviewed evidence, **[V]** vendor or practitioner claim, **[D]** our own data from the
first run, **[T]** thin evidence, our reasoning. Details of the first run with identifiers
are in `docs/acme/private/retro-2026-12-12.md` (local only).

---

## 1. What the first run showed

About 3.5 hours, 174 agent turns, 4 agents, about USD 11. **[D]**

| Symptom | Evidence | Root cause |
|---|---|---|
| No case ever closes | 11 cases, 0 resolved, 0 approval requests ever made | No exit condition for a case; "verify authority first" loop; asks were for records, status and "who is authorised", never for a decision with a proposal |
| We talk to the wrong people | 27 mails to the customer's staff, 1 to a supplier; staff answer "check your data", "not my area" | Prompts forbade supplier contact; supplier questions sent to customer staff who "do not speak for suppliers" |
| Slow and timid | Follow-ups scheduled 5–9 h ahead (once "Monday"); real replies arrive in about 3 min; utilisation about 27 % | Purely reactive scheduler; nobody hunts for problems; office-hours deferral; hedging and thrift language in prompts; a junior with only mail tools owned every case |
| Coordination noise | About 11 internal messages per external action; about 30 % of agent messages were work, 35 % relays, 35 % process churn | Persistent colleagues relaying through chat instead of working on a shared record |
| Most documents never read | 27 % of files opened; 60 % of reads were re-reads; 264 of 298 order confirmations unread; reading all of them costs well under USD 1 | No ingestion step; one file per tool call; nobody owns knowing the data; reads not kept |
| Memory does not work | 75 notes with 75 different timestamp-like subjects; duplicates; stale rules; the briefing shows only the newest 65, so foundational facts fell out; no customer filter | Memory is a private log, not knowledge; append-only shared base; recency instead of relevance |
| The CEO does not manage | 0 experiments, 0 evaluators created, 0 config changes to workers; 19 of 20 reviews "keep, no change"; 64 % of spend, much of it reviewing a junior's mail | Wrong numbers, nothing forcing hypothesis → change → measure, management role mixed with mail review |
| Evals measure form | Two judges never fail; one judge's six failures are all false positives; the email judge v2 passed all drafts reviewers rejected (v1 caught all of them); score "improvements" coincided with developers loosening judges; scores pooled across judge versions | Generic judges written before error analysis; no gold set; no outcome metric |

The previous session also drifted to a demo script while the product did not work. Cause:
"all modules built, tests green" was read as "done", and a reviewer's timeline was copied
into the plan as if it were the founder's.

The lesson that ties these together: **the system was built to look like a company, not to
finish work.** Each design section below is judged by one question: does it make cases end
in an outcome on real data?

---

## 2. The founder's directions and what the research says

| # | Direction (founder, 12 Dec) | Verdict | Refinement |
|---|---|---|---|
| F1 | Layered context, like Claude Code: some always loaded, the rest on demand; what is needed most rises, what is not needed can be forgotten | **Keep the layers; change the rule for what rises and what is forgotten** | No system uses access frequency as importance. Always-loaded content is chosen by *type* and capped in size (Claude Code CLAUDE.md and MEMORY.md caps, Letta core blocks) [V]. Importance is set at write time from content (Generative Agents) [E] or learned from outcomes (ExpeL, Xiong et al.) [E]. Forgetting follows *truth* (superseded, expired) [E, Zep/Graphiti], and the biggest lever is *what is admitted*, not what is forgotten: quality-gated writes beat add-all by 15–25 points, and add-all can fall below no memory at all [E, Xiong et al. 2025]. Frequency is a secondary signal for pruning noise |
| F2 | Learned knowledge belongs to the company, not the agent | **Keep**, with provenance, gating and supersession | Shared memory without provenance spreads errors and is an injection target: a sentence in a supplier mail must never become a company rule [E, MINJA, AgentPoison]. Shared means *accessible*, not *injected* [V, Anthropic context engineering] |
| F3 | Knowledge must help the next customer | **Keep for procedures and evals, not for facts** | Abstracted procedures transfer and the gain grows with distance (AWM: +24.6 % / +51.1 % relative) [E]; facts about people, prices and terms do not transfer and must not leak |
| F4 | Extract company knowledge: people, roles, authority | **Keep, as master data, not as memory** | The authority answer was in the customer's own policy all along (unmapped exceptions go to the head of procurement) [D]. Org, roles, authority rules and positions are typed, versioned records extracted at ingestion |
| F5 | An agent company, not a human company: hire in minutes, kill when not needed, no waiting, agile | **Keep the spirit; hire *workers*, not *colleagues*** | Splitting sequential, stateful work across agents makes it 39–70 % worse; parallel, read-heavy work gains up to +81 % [E, Google/MIT 2025, 180 configurations]. Independent agents amplify errors 17×, an orchestrator checkpoint 4.4× [E, same]. "The open problems are all communication problems" [V, Cognition 2026]. So: cheap, ephemeral workers for parallel reading and checking; one owner per case; persistent identities only where an outside party needs continuity |
| F6 | Separate a "god" (overseer) from the CEO, so the CEO does real work | **Keep the separation of doer and evaluator; postpone a separate CEO** | The one field test of a CEO agent over a worker agent found the CEO added little because it shared the worker's blind spots; procedures and tools helped more [E, n=1, Anthropic Project Vend 2]. Self-correction without external signal does not work [E, Huang et al.]; optimisers that do work all use candidate → frozen eval → keep if better [E, DSPy, GEPA, ADAS, DGM]. An overseer without that loop and without honest numbers would repeat "19 of 20 keep". With one customer, a "CEO with real work" is the account lead; a separate CEO appears when the second customer does |

---

## 3. Operating model: how work ends

### 3.1 The case is the unit of work

A case is a structured record, not a chat thread: trigger, evidence (document references),
money or days at stake, deadline, owner, state, next action with a date, outgoing and
incoming mail, decision, resolution. Coordination happens by reading and writing the case,
not by relaying messages [E, MetaGPT; V, Claude Code task lists; E, Project Vend: "bureaucracy matters"].

**One owner, the only writer.** The agent that owns a case has every tool it needs (data,
documents, mail). Capability decides ownership, not rank [E, Google/MIT; V, Cognition].

### 3.2 Lifecycle

`detected → evidenced → routed → action out → awaiting (dated) → decided → executing → verified → closed(resolution code)`

- **"Waiting" is a sub-state with a date and an escalation path, never an end.**
- **"Decision made" is a valid close even when the decision is "do nothing"** (waived,
  accepted, let lapse), if the right role made it explicitly.
- **"Informed someone" is not a close.**
- A close is *verified*: the next data sync or a document shows the change, or the
  decision is recorded with its source mail.

[V/strong, SAP invoice verification and QM practice; Microsoft Dynamics 365 procurement agent spec]

### 3.3 Exit conditions per case type (generic, transfer to any customer)

| Case type | Resolutions | Decider (by role) | Closing evidence |
|---|---|---|---|
| Contract renewal due | renewed / renewed with changes / lapse and re-bid / short extension | Head of procurement (+ CPO per policy) | Amendment in the supplier folder with a new end date, or a recorded decision with an owner and date |
| Price above contract | accept and amend / reject → corrected confirmation or credit note / partial / one-time accept | Category lead or head of procurement | Supplier's corrected price or credit, or a recorded decision; later orders checked on the next sync |
| Supplier price-increase notice | reject (hold contract) / negotiate / accept per clause | Same | Reply sent before the supplier's deadline citing the clause, plus the supplier's acknowledgement or an approved figure |
| Expired conditional supplier release | extend (as policy allows) / full release / block source | Category lead + supplier quality, jointly | Written extension or release on file, held orders move, or volume moves to the other source |
| Failed incoming lot in usable stock | return / sort or rework at supplier cost / concession / scrap and claim; 8D | Quality | Lot blocked or returned (or a concession on file), and the supplier acknowledged with a containment date. Full 8D is a separate case |
| Short receipt / order closed short | backorder / credit / accept short | Buyer | Supplier ship date for the remainder or a credit, and the order matches reality |
| Booked quantity ≠ delivery note | correct posting / count | Receiving or inventory, with IT | Corrected figure appears in the next data snapshot |
| Late or unconfirmed order | confirmed / rescheduled / expedited / split / re-sourced | Buyer; expedite cost per policy | Confirmation with a date that covers the need, or a mitigation decided before the stock-out date |
| Late-delivery penalty | claimed / waived with reason | Buyer or category lead | Claim acknowledged, or waiver recorded |
| Internal directive (memo, engineering change) | done / partly done / not applicable | The directive's owner | The deliverable the directive asks for (for example quotes from both sources, written supplier confirmations of a revision) |

These types and rules are **data** (a case-type registry), not code. A new customer gets the
same registry; an agent may propose a new type. [T for the registry design; types from
procurement practice above]

### 3.4 Who we ask, and what

- **Facts about a supplier come from the supplier**: confirmation, ship date, corrected
  price, 8D, capacity, quote. Write to the supplier first. [D: the one supplier mail got
  facts in 2 minutes; the brief: customer staff "do not speak for suppliers"]
- **The customer's people are asked for decisions and for facts that are in no file.**
  Never for a record that is in our data, never for a document they said they will not send,
  never for "who is authorised".
- **Routing comes from the authority rules** (section 4.2): action type × value × category →
  role → person (respecting vacancies and deputies). Unmapped exceptions go to the role the
  policy names for exceptions. If a person says "this comes to me", that is enough to ask
  them. State the basis ("routing to you per policy section X") and let them redirect.
- **Decision request format** (bottom line first, one decision per mail, readable on a phone):

  ```
  Subject: DECISION by <date> — <topic> (A/B/C)
  Recommend A: <action>. Reply "A", "B" or "C".
  Why now: <deadline and the cost of doing nothing>.
  A) <recommended> — effect   B) <alternative> — effect   C) do nothing — effect
  After your reply I will: <the concrete next action we take>.
  Evidence: <two facts with document references>.
  ```

  Every option must be something our agents can carry out after the reply.
  [V, BLUF practice; D: the head of procurement asked for short mails readable on a phone]

### 3.5 Autonomy by risk of the action, not rank of the author

| Tier | Actions | Control |
|---|---|---|
| 0 | Reading, analysis, internal notes, routine supplier status and data requests, reminders | Automatic |
| 1 | Supplier mails that request information or restate known facts; decision requests to the customer's people | Automatic plus a **clean-context checker** (cheap model, checklist: no commitment, right order and part, right recipient, not already answered, tone) |
| 2 | Anything that commits money or changes terms: accepting or rejecting a price, a claim, an order change, a new supplier | Only after a recorded decision by the customer's named decider |

Classes move down a tier as their measured acceptance rate rises. Approval is keyed to the
action. A manager reading every junior mail is the anti-pattern that cost most of the budget.
[V, OpenAI agent guide; V, SCMR "credit limit" for procurement AI; V, Cognition clean-context
reviewer; D: 79 % of drafts were approved unchanged]

### 3.6 No office hours

Counterparts answer in minutes at any hour. A follow-up is measured in minutes. A wait is
dated, and the owner works on something else meanwhile. [D]

---

## 4. Knowledge layer

Four stores, separated by **kind of knowledge**, each with its own write path. Agents do not
own knowledge; the company does. [E/V synthesis below]

### 4.1 Records: what the documents say (ingestion)

- **Every file is read once, outside the agent loop**, when it appears or changes: transcribe
  (text layer or vision), classify the document type, summarise in English, pull out
  identifiers (orders, parts, delivery notes, dates). Cached by checksum, with a limit per
  batch. [D: under USD 5 for the whole corpus]
- **Typed extraction into SQL tables**, one per document type (order confirmation lines,
  delivery note lines, contract clauses, notices), each row with source file, page and quote,
  so agents can join them with the ERP tables. Finding mismatches is a join, not reading.
  [E: vector retrieval is near zero on aggregation questions (TAG); plain RAG beats GraphRAG
  on fact lookup and GraphRAG costs 40–400× the tokens (GraphRAG-Bench); exact identifiers
  favour exact or full-text search]
- **A document-type registry is data**: agents define a new type and its fields from a few
  samples; the pipeline fills it. A second customer's "order confirmation" maps to the same
  type. [T]
- **Full-text search** over transcripts and English summaries for prose (contract clauses,
  notices, mail). No vector database and no graph database for now; add embeddings only if a
  measured miss needs them.
- Agents see coverage as "indexed / extracted / cited", so "know the data" is visible work.

### 4.2 Company model: who decides what (master data)

Typed, versioned records extracted at onboarding and on change: company, site, calendar,
person, role, **position** (can be vacant, has a valid-from date), reporting line,
**authority rule** (action type × threshold × currency × role × joint or single × deputy ×
source clause), supplier, supplier contact, supplier release status, part (revision,
criticality), part source (supplier × part × share), contract, clause, internal directive
with a due date. Sources disagree (an org chart names a future holder of a position a
contact list calls vacant; plan volumes differ from the profile), so each record keeps its
source and validity. Only a source document or a human statement changes it. [V/strong,
delegation-of-authority practice; D for the sources]

### 4.3 Learned knowledge: claims, not notes

One table of claims about entities, replacing free-text notes:

- **Subject is an entity** (a supplier, a person, a part, a contract), not a timestamp.
- **Validity**: valid from / valid to, recorded at, superseded by. Contract claims expire with
  the contract. Nothing is deleted or edited in place; a new claim supersedes the old one.
  [E/V, Zep/Graphiti bi-temporal model]
- **Provenance and trust tier**: source document, mail, trace; system data > customer staff
  statement > supplier statement > agent inference. Supplier content can never become a rule
  or an authority. [E, MINJA, AgentPoison; V, Collaborative Memory]
- **Criticality set at write time** from kind (authority, contract term, safety, cost, nice to
  know), not from how often it is read. [E, Generative Agents importance]
- **Admission gate**: a claim must cite a source; agent inferences enter as low-confidence
  observations. Writes reconcile with existing claims on the same subject: no-op, confirm, or
  supersede. [E, Xiong et al.; V, Mem0 operations without its destructive delete]
- **Consolidation in the background** (between runs): merge duplicates, demote claims that
  preceded failed outcomes, propose procedure updates. [E/V, Letta sleep-time compute,
  ExpeL voting, Xiong history-based deletion]

Scope: a claim belongs to the customer (shared with every agent working for it). Agent-private
state is only scratch work for the current task and is discarded.

### 4.4 Procedures: how we work (portable)

Playbooks in the shape of a skill: a name, a one-line description (always visible), a body
loaded when relevant, pointers to queries and tools. Examples: "check every confirmation
against its order", "write a decision request", "handle a supplier price notice". They are
customer-neutral by construction and stored with their eval cases. A customer-specific lesson
becomes a procedure only through an explicit promotion step that removes identifiers and is
reviewed. [E, Voyager, AWM; V, Claude Code skills]

### 4.5 What each turn sees

| Layer | Content | Rule |
|---|---|---|
| Always (small, capped) | Customer card (who decides what, hard rules, critical valid claims), the role's procedure *descriptions*, the case or task at hand | Chosen by type and criticality; a hard size cap forces consolidation, nothing is evicted silently [V, Claude Code, Letta] |
| Task-scoped | Claims and records about the entities in this task (this supplier, this order, this person) | Filtered by customer and validity; ranked by criticality, entity match, confidence, then recency |
| On demand | Procedure bodies, document search, SQL over records, full documents | Tools [V, Anthropic just-in-time retrieval] |

Each turn records which claims were injected and which were cited, as a retrieval step in
Langfuse. [V, Langfuse "improve retrieval" angle]

### 4.6 What transfers to the next customer

| Transfers | Never transfers |
|---|---|
| Document types and their fields; case types and exit conditions; procedures; the decision-request format; evaluator logic and pattern-level eval cases; supplier *behaviour* only for the very same supplier | People, positions and authority; prices and contract terms; case facts; raw documents and extracted rows |

---

## 5. Organisation

- **Persistent roles are few** and exist for continuity toward outside parties or for
  accountability: the account lead for the customer (owns cases, talks to the customer's
  people), case owners as needed, and the overseer. Specialist knowledge lives in procedures
  and tools, not in standing colleagues. [E, Google/MIT; V, Cognition; E, Project Vend]
- **Ephemeral workers** are spawned by a case owner or the account lead for parallel,
  read-mostly tasks: "check every confirmation of these suppliers", "draft three options",
  "find the clause". Each gets a brief (objective, inputs, output format, read-only tools,
  token and turn cap, timeout), returns a structured result to the case, and ends. Workers do
  not message each other; the owner is the checkpoint. Hiring is cheap; idling is not allowed.
  [V/E, Anthropic multi-agent research system, AgentVerse, Captain Agent, Claude Code subagents]
- **Proactivity comes from detectors, not from agents looking for something to do.** On every
  data sync, deterministic checks and cheap model passes look for unconfirmed or late orders,
  prices off contract, notices and directives with deadlines, and open or update cases.
  Inbound mail wakes the case owner at once. Due dates on cases wake owners. Agents with
  nothing due cost nothing. [V, ambient agents; D: the system was purely reactive]
- **The overseer** sits outside the company's work. It reads Langfuse, owns budgets, agent
  templates and autonomy tiers, and changes them through the loop in section 6.4. It never
  edits the judges it is measured by. A separate CEO role waits for the second customer.

---

## 6. Evals and the management loop

### 6.1 Layers

| Layer | What | How |
|---|---|---|
| 0 Hard checks | Evidence values exist in the source; approval state respected; mail has a reference, an ask and a deadline; recipient allowed | Code, against the database, both in the tools and as Langfuse scores. Replaces the approval judge, whose failures were all false positives [V, tau-bench style state checks] |
| 1 Calibrated judges (two or three) | Mail quality (right recipient, already answered?, duplicate?, priority, clear decision), finding supported by source rows | Binary with "unknown", versioned, each with a measured true-positive and true-negative rate on a gold set; a judge below the bar is marked uncalibrated and its scores are not used [E/V, Shankar et al.; Hamel Husain; Eugene Yan; Anthropic agent evals] |
| 2 Benchmarks with answer keys | Analyst recall weighted by **money**, precision against the key (not via a judge), negatives where nothing is wrong, several runs per config | Answer key per customer, scoring code shared |
| 3 Outcomes | Cases closed with a resolution, money recovered or avoided, time to decision request, time to decision, reply received before deadline | Code on the database; a leading-indicator funnel because real outcomes are slow |

### 6.2 Per role

| Role | Measured on |
|---|---|
| Analyst / detectors | Money-weighted recall and precision against the answer key; false findings |
| Case owner / account lead | Cases reaching a resolution; time to decision request; questions sent to the right party; asks answered |
| Mail checker | Agreement with human rejections |
| Overseer | Share of changes with a written prediction; prediction accuracy; changes that held on held-out data; its own cost share |

Attributing a case outcome to one agent automatically is unreliable [E, Who&When: step-level
attribution around 9 % on one subset], so each role is judged on the artefact it controls.

### 6.3 Evaluating the evaluators

- Gold set per judge from real human decisions (the reviewers' accept and reject decisions
  on drafts, with their notes) plus synthetic negatives (good mails mutated with a wrong order
  number, wrong amount, missing ask, wrong recipient). Dev split for tuning, held-out split
  run once per frozen version. [E/V, Hamel Husain critique shadowing; Langfuse judge calibration]
- Scores carry the evaluator version; no chart or decision pools versions.
- "Judge score up while human acceptance is flat" is an alarm. Invariance probes: polish a
  bad mail and check the judge does not flip.
- A sample of judged traces goes to an annotation queue for the founder to label.
- Be honest about small numbers: below about 60 labels per failure mode, agreement claims
  have wide intervals. [V, Hamel Husain]

### 6.4 The overseer's loop (forced)

1. Observe a failure cluster in traces and scores.
2. Write a hypothesis and a predicted change on a named metric.
3. Change only agent prompts, configs, tiers or procedures, never evaluators or datasets.
4. Run on the frozen dataset version, several runs, against the baseline.
5. Keep the change only if the held-out metric moves beyond the noise band and no hard
   check or human metric regresses.
6. Record predicted versus observed; this is the overseer's own score.

A review that changes nothing must name the metric it checked and why no experiment is
warranted. [E, GEPA, DSPy, ADAS, DGM; E, DGM objective hacking as the warning]

### 6.5 The Langfuse stories this enables

1. **"Our judge was lying to us."** Human decisions vs judge scores showed the email judge v2
   passed every draft reviewers rejected. Recalibrated on a gold set; agreement and
   true-positive rate before and after, per version. (Evidence already in hand; needs more
   labels.)
2. **"Rules belong in code."** Approval judge false positives replaced by a state check:
   false positives to zero on the same traces.
3. **"Retrieval made the agents know the customer."** Re-read rate, share of cited facts that
   were in the briefing, and benchmark recall before and after the knowledge layer.
4. **"The overseer's change worked, measured."** One change with a prediction, kept on
   held-out data.

---

## 7. Data over time

- The portal serves only its current state. There has been one data drop so far (new
  directive, engineering change, price notice, scans; changed orders, stock and plan) and it
  changed the work. More will come.
- **Keep a snapshot of every sync from now on** (content-addressed), so every future drop can
  be replayed.
- **Replay is an eval, not the live run**: "before the drop / after the drop: did the company
  catch what changed?" The kickoff versions of the changed files were overwritten, so the
  first replay is approximate (withhold the added files only) and must say so.
- The live company always runs on the portal's current state.

---

## 8. Reset and migration

The wrong foundations are in code and prompts, not in the database; a reset alone fixes
nothing. Order:

1. Export what is valuable: all mail threads into `docs/interviews/` (the logging rule was
   not followed), reviewers' draft decisions and notes as eval labels, the sync history, the
   first-run cases as a reference list. A full database dump is already taken
   (`data/db-archive/`, local).
2. Build the new foundations.
3. Start a fresh company that **knows the earlier conversations** (they are real facts about
   the customer's people, and the people may remember them), but none of the old notes.
4. Langfuse keeps the first run as the "before".

---

## 9. Where it plugs into the code (from the code map)

| Seam | Today | Change |
|---|---|---|
| Turn context, `runtime/agent.py` (briefing assembly) and `runtime/memory.py` `briefing()` | Newest 40 own + 25 shared notes | Layered briefing from section 4.5 |
| `memories` table, `remember`/`kb_write`/`forget` | Free text, shared rows can never be corrected | Claims with entity, validity, provenance, supersession |
| Document read and extract cache, `workspace/documents.py`; sync notification `workspace/watch.py` | Cache per exact question; no index | Ingestion pipeline, document-type registry, typed tables, full-text search |
| Tool loop, `runtime/agent.py` | Sequential | Read-only tools in parallel; worker results return here |
| Scheduler, `runtime/scheduler.py`; wake rules `runtime/messaging.py` | Wakes only on messages; duties skipped when nothing is new | Detectors on sync; case due dates; immediate wake on inbound mail |
| Registry and agent identity, `runtime/registry.py` | Only persistent agents | Worker kind with parent and lifecycle, filtered from colleague lists, team metrics and the world view |
| Case status and approvals, `runtime/tools_builtin.py`, `runtime/api.py` | Free-text types; approvals answerable only from the UI | Case-type registry with exit rules; decision requests answerable by mail (`record_decision`), linked to the mail thread |
| Mail ingest and send policy, `mail/service.py`, `mail/provider.py` | Outreach limits only in prompts; auto-replies look like answers | Policy in code by action risk; auto-reply detection that writes a person's availability |
| Score aggregation, `management/performance.py`, `management/evaluators.py` | Pooled across judge versions | Version-aware scores, outcome metrics, the overseer's own tools |
| Prompt sources: charter in code, CEO prompt seeded once, worker prompts only in the database | Not versioned in code | Role templates and procedures versioned in the repository |

Constraints: the event log is the frontend's whole state (renaming events breaks the world
view); there are no migrations, so table changes mean recreating tables, which the reset
allows.

---

## 10. Order of work (by dependency, not by clock)

1. **Operating model in code**: case-type registry with exit rules, decision requests that
   close by mail, supplier-first routing, autonomy by action risk, no office hours, prompt
   cleanup. Small, and everything else is measured against it.
2. **Knowledge foundation**: ingestion and document index, company model from the customer's
   own org chart, policy and contacts, claims instead of notes, layered briefing. The thing
   that makes agents ask the right questions.
3. **Detectors and workers**: checks on every sync that open cases; ephemeral workers for
   parallel reading.
4. **Evals**: hard checks in code, version-aware scores, gold sets from human decisions,
   calibrated judges, outcome metrics, money-weighted benchmark.
5. **Overseer** with the forced loop; the CEO question revisited with the second customer.
6. **Reset and fresh run**, then the second customer (Nordholz demo data) as the portability
   test: same registries and procedures, no code change.

Each step ends with a run on real data and a look at whether cases move toward a resolution.

---

## 11. Thin evidence, stated openly

- No study compares persistent LLM "employees" with ephemeral workers in business
  operations (Project Vend is a single case).
- No published method for evaluating a manager agent; the loop in 6.4 is borrowed from prompt
  optimisation.
- Cross-customer transfer of procedures is shown for web and QA tasks, not procurement.
- Defences against memory poisoning beyond provenance and trust tiers are young.
- Autonomy thresholds in the literature are illustrative.
- Some 2026 preprints cited by the research (judge gaming, reward hacking in prompt loops,
  shared-state patches) were not verified by us.
- Vendor memory benchmarks (Mem0, Zep, Letta) are self-reported and disputed.

---

## 12. Decisions the founder needs to make

1. The six directions as refined in section 2 (especially F1: forgetting by validity rather
   than frequency; F5: workers, not colleagues; F6: overseer now, separate CEO with the
   second customer).
2. The operating model in section 3: case lifecycle and exit rules, supplier-first, decision
   requests, autonomy by action risk.
3. Whether the overseer is an LLM agent with narrow tools (recommended) or a rule set.
4. How the overseer and ephemeral workers appear in the world view.
5. The reset plan in section 8.

---

## Sources

Memory and context: Claude Code memory, skills and subagents docs (code.claude.com/docs);
Anthropic, "Effective context engineering for AI agents", "Effective harnesses for
long-running agents", "Equipping agents for the real world with Agent Skills", memory tool
docs; MemGPT (arXiv 2310.08560) and Letta docs; sleep-time compute (2504.13171); Generative
Agents (2304.03442); Zep/Graphiti (2501.13956); Mem0 (2504.19413); A-MEM (2502.12110);
LangMem conceptual guide; Xiong et al., "How memory management impacts LLM agents"
(2505.16067); ExpeL (2308.10144); MINJA (2503.03704); AgentPoison (2407.12784); Collaborative
Memory (2505.18279); TAG (2408.14717); GraphRAG-Bench (2506.05690); Voyager (2305.16291); AWM
(2409.07429); Lost in the Middle (2307.03172).

Organisation: Anthropic, "How we built our multi-agent research system"; Cognition, "Don't
build multi-agents" and "Multi-agents: what's actually working"; Google/MIT, "Towards a science
of scaling agent systems" (2512.08296); MAST (2503.13657); Claude Code agent teams docs; OpenAI,
"A practical guide to building agents"; Anthropic, Project Vend phase 2; TheAgentCompany
(2412.14161); MetaGPT (2308.00352); ChatDev (2307.07924); AgentVerse (2308.10848); Captain Agent
(2405.19425); ADAS (2408.08435); Huang et al. on self-correction (2310.01798); Reflexion
(2303.11366); GEPA (2507.19457); Darwin Gödel Machine (2505.22954, sakana.ai/dgm); LangChain,
ambient agents.

Evals: Shankar et al., "Who validates the validators?" (2404.12272); hamel.dev (LLM judge,
evals FAQ); eugeneyan.com (LLM evaluators, product evals); Zheng et al., MT-Bench judges
(2306.05685); JudgeBench (2410.12784); Anthropic, "Demystifying evals for AI agents"; tau-bench
(2406.12045); OpenAI agent-evals guide; Who&When (2505.00212); Langfuse docs (LLM-as-a-judge,
annotation queues, score analytics, experiments via SDK, judge calibration guide).

Procurement: SAP MM and QM documentation (invoice verification tolerances, quality
notifications); Oracle procurement data model; Microsoft Dynamics 365 procurement agent
(learn.microsoft.com); VDA 8D volume; IATF 16949 comparison matrix (DNV); SCMR, "Give your
procurement AI a credit limit"; delegation-of-authority practice (Tallyfy, Umbrex); OASIS UBL
2.1; public material from Lio, Didero, Tacto, Pactum, Keelvar, Fairmarkit, Archlet, Zip.
