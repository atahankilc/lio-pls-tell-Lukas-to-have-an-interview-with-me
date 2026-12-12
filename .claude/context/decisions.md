# Decisions

Append-only log, newest last. A decision that is reversed gets a new entry that names
the one it replaces; old entries are not edited.

Format:

```
## D-00X  Title  (date, who decided)
Decision: ...
Why: ...
Consequence: ...
```

---

## D-001  We do the Lio track  (11 Dec 2026, user)
Decision: Our main challenge is Lio's "Keep the Line Running".
Why: User's choice.
Consequence: Deliverable is a real agentic product on Acme data plus a creative pitch video.

## D-002  We also enter the Langfuse challenge  (11 Dec 2026, user)
Decision: Langfuse is used for tracing and evals, and we aim for "best use of observability and evals".
Why: It has its own prize and fits an agent product.
Consequence: Tracing from the first LLM call. We need a visible, measured improvement
that came out of Langfuse data, not just traces that exist.

## D-003  Claude Code is the only coding agent  (11 Dec 2026, user)
Decision: Only Claude Code writes code in this repo. No other AI coding agents.
Why: User's choice.
Consequence: OpenAI is used only at application runtime, never as a coding tool.

## D-004  Two LLM providers at runtime  (11 Dec 2026, user)
Decision: The application may use both OpenAI (about $150 credits) and Anthropic
(about $100 credits). The user has no preference for the order.
Why: Both budgets are available.
Consequence: See `providers.md`. Which provider does what is still open (Q-010).

## D-005  Portal data stays out of git  (11 Dec 2026, Claude, follows from the rules)
Decision: `data/` and the source PDFs are gitignored. Docs describe data, they do not copy it.
Why: The GitHub repo is public and the Lio fine print says the data must not be shared
outside the team.
Consequence: Every machine syncs its own copy with `scripts/sync-portal.sh`.

## D-006  Product direction: a self-managing company of agents  (11 Dec 2026, user)
Decision: We build the vision in `vision.md`: an organisation of agents that grows
organically, with Langfuse as the management layer (CEO hires, reviews, retunes).
Why: User's idea. Fits the Langfuse challenge closely and gives "sell to everyone" a
natural form.
Consequence: Supersedes the open product question Q-040 at the level of concept; the
concrete first pain is still open.

## D-007  Build it as a vertical slice  (11 Dec 2026, user, on Claude's proposal)
Decision: One real Acme job with two or three worker agents; agent = config (role
prompt, model, tools, memory); a narrow but real CEO loop driven by Langfuse data;
sales and full swarm last or as roadmap.
Why: About 28 hours left and Lio judges real procurement work on real data.
Consequence: Anything that widens beyond the slice waits until the slice runs end to end.

## D-008  The first pain is chosen after data discovery  (11 Dec 2026, user)
Decision: We do not pick the Acme pain until the data has been explored.
Why: Evidence first.
Consequence: Three `data-explorer` runs started Fri evening; results go to `docs/acme/data-map.md`.

## D-009  Happy path over completeness; mock data or time-lapse allowed  (11 Dec 2026, user)
Decision: We pick a happy path and do not chase perfection. To make organisational
growth visible we may generate or find mock data, or replay history as a time-lapse.
Why: The point is to see the growth, not to end up with a 30-agent company.
Consequence: Mock or replayed runs must be kept visibly separate from the real-data
run, since "no mockups" is a Lio criterion (Claude's caveat).

## D-010  Parallel implementation across several Claude Code sessions  (11 Dec 2026, user)
Decision: Implementation is split into workstreams that separate Claude Code sessions
build in parallel. The main session tells the user when to open one and with what brief.
Why: Speed.
Consequence: Interfaces between workstreams are written down before sessions start;
each session works in its own git worktree or branch. Still Claude Code only (D-003).

## D-011  Frontend: a three.js agent world  (11 Dec 2026, user)
Decision: The UI is a three.js scene with Polier-style characters walking around,
visiting the customer or suppliers, a god-like CEO above, click to inspect or chat.
Why: User's vision; also serves "taste" and the pitch video.
Consequence: The backend must emit a live event stream (who does what, who talks to
whom, where). Frontend is not the first priority but can be built in parallel against
that stream.

## D-012  Stack  (11 Dec 2026, Claude, delegated by user: "whichever is better")
Decision: Backend Python 3.12 + FastAPI + SQLAlchemy + Postgres (Docker), managed with
`uv`. Frontend React + Vite + TypeScript + plain three.js. Anthropic and OpenAI SDKs
behind a thin provider layer, every call traced in Langfuse. No agent framework: our
own small agent loop, because agents are configs that the CEO changes at runtime.
Why: Fastest path to a working system for this team; Python has the best document and
data tooling; a custom loop keeps "agent = config" simple and fully traceable.
Consequence: The earlier hackathon project (`~/Documents/construction-hackathon`) may be
mined for ideas and the mascot style, but nothing is copied for convenience at the cost
of quality; this is a new build (user's instruction).

## D-013  Email through AgentMail  (11 Dec 2026, user)
Decision: The app sends and receives email through AgentMail inboxes on the shared
`@agentmail.to` domain. No new Google account, no own domain.
Why: Works without DNS; has threads, reply and polling. Resend would need a domain.
Consequence: Free plan limits (3 inboxes, 100 sends a day, a footer). Mail sits behind a
provider interface. The inbox address must be registered as a sender in the portal.

## D-014  First job: contract compliance. First hire trigger: the carton shortage  (11 Dec 2026, user, on Claude's proposal)
Decision: The company's first real job for Acme is contract compliance (prices and
orders against framework contracts, unclaimed penalties, expiring contracts), acting by
email and routing decisions to Acme's people. The shortage risk on a packaging part is
the second job and the event that makes the CEO hire a chaser.
Why: Largest and clearest money, clean business model (share of recovered money), real
actions by email, natural role split, and measurable evals because we know the answers.
Consequence: Books-versus-reality (receiving scans) is out of scope for now.

## D-015  Parallel sessions share one directory, split by path  (11 Dec 2026, Claude; refines D-010)
Decision: Sessions do not use worktrees or branches. Each owns a path
(`docs/architecture.md`, Layout and ownership), nobody but the main session commits.
Why: No merge work, no need for an initial commit before starting, and the code is
structured as independent modules loaded through `app/plugins.py`.
Consequence: Shared files are touched only through `uv add` and the main session.

## D-016: The startup is called "Atem" (Fri 11 Dec, evening)

The user: "Atem şirketin adı"; the site atem-lab.com (the user's real startup site) goes
at the bottom of mail signatures. The AgentMail inbox carries the
`atem-lab` name. Used from the first email to Acme onwards. Not yet decided: whether
agents state in their mail that they are AI agents (main session recommends yes), and
whether hired agents get generated personal names.

## D-017: Agents say they are AI agents in their mail; first real mail is sent by an agent (Fri 11 Dec, evening)

The user: "yazsın". Signature of agent mail: name, "<title> (AI agent), Atem", "on
behalf of <customer> Procurement", atem-lab.com. Hired agents get generated personal
names. The founder does not send mail by hand under their own name: the first real mail
to Acme is found, written and sent by a hired agent, with the user approving the first
ones before they go out.

## D-018: Outgoing mail is approved by the author's manager; approval can be delegated (Fri 11 Dec, evening)

The user: "o işle kim sorumluysa o onaylar. Bir şirkette her şeyi CEO mu onaylar ... şirket
büyüyünce onun da delegasyonu yapılır". A draft goes to the author's manager in the org
chart, who approves or rejects it with a note. A manager can let a report send without
review (`scope.mail_autonomy = "send"`) when the numbers support it, and take it back.
The founder reviews only mail by the top agent, and can still decide any draft.
Refined the same evening: "senior ... zaten o bilmeli neyi nasıl yapması gerektiğini, o gidip kimden izin
istesin". Default autonomy follows the tier: senior sends without review, mid and junior go to their
manager. An explicit setting from above overrides it both ways (block a senior, trust a junior).
Until this is live, the main session reviews drafts as the founder's stand-in ("sen araya giren kişi ol").
Consequence: replaces the founder-approves-everything default of D-017.

## D-019: Redesign on the foundations document (Sat 12 Dec, after the first run; user)

The user read `docs/design/foundations.md` and accepted it: "okudum, önerilerin de ok. kararları
decisions.md'ye yaz ve başla." The first run produced no outcomes (retrospective in
`docs/acme/private/retro-2026-12-12.md`, local). D-020 to D-026 record the accepted parts. The
foundations document is the reference for the reasoning and the sources.

## D-020: Knowledge layer: layers by type, forgetting by validity, knowledge owned by the company (Sat 12 Dec; user, refined by research)

The user's direction: layered context like Claude Code, most-needed knowledge rises, the rest can be
forgotten; learned knowledge belongs to the company, not the agent. Refined: the always-loaded layer
is chosen by type and criticality and is size-capped; knowledge is forgotten when it is superseded or
expires, not when it is unused; writes pass an admission gate (source required). Four stores: records
from ingestion (every file read once, typed extraction into SQL tables, full-text search),
the company model as master data, claims about entities (validity, provenance, trust tier,
supersession, never deleted), and portable procedures. Shared means accessible, not injected. Supplier
content can never become a rule. No vector or graph database for now.
Consequence: replaces the `memories` design and the recency briefing (foundations §4).

## D-021: Company knowledge is master data (Sat 12 Dec; user)

The user: people, roles and authority should be extracted. Persons, positions (can be vacant,
valid-from), reporting lines and authority rules are typed, versioned records extracted from the
customer's own org chart, policy and contacts. Routing of decisions follows the authority rules; a
person's statement "this comes to me" is enough to ask them. Agents never ask "who is authorised".

## D-022: Operating model: cases end in an outcome (Sat 12 Dec; user, on Claude's proposal)

A case is a structured record with one owner who is its only writer. Lifecycle with dated waits;
"waiting" and "informed" are never an end; a decision (including "do nothing") by the right role is a
valid close; closes are verified in data or by the recorded decision. Exit conditions per case type
live in a case-type registry (data, not code). Facts about a supplier are asked from the supplier
first; the customer's people are asked for decisions in the decision-request format, one decision per
mail, options we can execute. No office hours: follow-ups in minutes. (Foundations §3.)

## D-023: Autonomy by the risk of the action, not the rank of the author (Sat 12 Dec; user, on Claude's proposal)

Tier 0 automatic (reads, analysis, routine supplier status and data requests); tier 1 automatic with a
clean-context checker (supplier information requests, decision requests to the customer's people);
tier 2 only after a recorded decision by the customer's named decider (anything that commits money or
changes terms). Classes move down a tier as their measured acceptance rate rises.
Consequence: replaces the tier-based review default of D-018 (manager reads every mid/junior draft).

## D-024: An agent company: workers, not colleagues (Sat 12 Dec; user, refined by research)

The user: hire in minutes, kill when not needed, no waiting, not a human company. Refined: few
persistent roles (the account lead for the customer, case owners as needed, the overseer); cheap
ephemeral workers spawned for parallel, read-mostly tasks with a brief and a budget, returning a
structured result and ending; workers do not message each other. Proactive work comes from detectors
on every data sync, inbound mail and case due dates, not from agents looking for something to do.

## D-025: Overseer separate from the work; a separate CEO waits for the second customer (Sat 12 Dec; user, refined by research)

The user: a "god" above the world, so the CEO can do real work. Accepted: an overseer (an LLM agent
with narrow tools, outside the customer's work) owns budgets, agent templates and autonomy tiers and
must follow the forced loop (hypothesis, predicted metric, change prompts or configs only, frozen
dataset with held-out split, keep only beyond noise, record predicted versus observed). It never edits
the evaluators it is measured by. With one customer the account lead does the "CEO's real work"; a
separate CEO role comes with the second customer.

## D-026: Evals measure outcomes and are themselves evaluated (Sat 12 Dec; user, on Claude's proposal)

Layers: hard checks in code (replace the approval judge), two or three judges calibrated on a gold set
from human decisions with true-positive and true-negative rates, money-weighted benchmarks with
answer keys and negatives, outcome metrics (cases closed, money, time to decision). Scores carry the
evaluator version and are never pooled across versions. Per-role metrics. Evaluator logic is portable;
answer keys and policies are per customer.

## D-027: Data over time and the reset (Sat 12 Dec; user)

Every sync is snapshotted from now on; replay of a data drop is an eval, the live company always runs
on the portal's current state. Reset order: export mail threads (into `docs/interviews/`), reviewers'
draft decisions and the sync history; build the new foundations; start a fresh company that knows the
earlier conversations but none of the old notes. Langfuse keeps the first run as the "before". A full
dump of the first run is in `data/db-archive/` (local). Planning has no hour estimates (the user:
"zaman sınırı 1 haftaymış gibi düşün").

## D-028: Step 1 contracts accepted; the step-1 run (Sat 12 Dec; user)

The user approved the operating-model and knowledge-schema contracts in `docs/architecture.md`
("Operating model", "Knowledge layer: schema"): "onaylıyorum, öneriler ok". With it:
- The fresh company starts with one account lead per customer from a repo role template; the CEO
  is not seeded until the overseer (step 5).
- The step-1 run uses a new, separate database that carries over only the earlier mail threads and
  messages, so agents know the conversations without the old notes and cases.
- Agents' mail goes out directly in that run (`MAIL_REQUIRE_APPROVAL=0`), controlled by the
  action-risk tiers and the checker: "ilk mailler direkt gitsin".
Consequence: D-018's manager review of drafts is no longer used (D-023).

## D-029: Mail moves from AgentMail to Resend Inboxes on the Atem domain (Sat 12 Dec; user, on Claude's proposal)

The user: "evet, Resend'e geçelim". Replaces D-013. The user already sends the atem-lab site's
contact mail through Resend; the domain is verified there (sending only, receiving not yet on).
Verified 12 Dec from Resend docs and the dashboard:
- Resend **Inboxes**: an address on our own verified domain, with threads stored and grouped by
  Resend, list/retrieve threads and emails, reply-in-thread (`POST .../threads/{id}/emails/{id}/reply`;
  Resend sets In-Reply-To/References). Polling works, no public webhook URL needed. Needs receiving
  (MX) enabled on the domain.
- Free plan: 3 inboxes, 100 mails/day and 3,000/month, **sent and received both count**, shared with
  the site's contact form (which uses almost none). 3 domains (1 used); a subdomain is a separate
  domain entry. 10 requests/s per team. No new-account recipient cap like AgentMail's (Q-050).
- The root domain has no MX record today, so receiving can be turned on without breaking other mail.
Consequence: a `ResendInboxProvider` behind `MailProvider`; AgentMail threads stay readable until
they close. Every new address is registered as a sender in the portal before it sends. Inboxes live on the
subdomain `team.atem-lab.com` (user: "alt domain olsun"), added in Resend on 12 Dec with sending and
receiving on (region eu-west-1); its DNS records (DKIM TXT, two SPF CNAMEs, one MX) go into GoDaddy.
The domain is verified for sending and receiving (12 Dec). The account stays on the free plan for
now (user: "şuan ücretsizde kalalım"); the mail module stops new mail for the day when sent plus
received mail at Resend reaches MAIL_PROVIDER_DAILY_QUOTA (default 90, leaving room for the site).
If the agents keep hitting it, a paid plan is reconsidered.

## D-030: Step 2 contracts accepted: ingestion, document types, company model, claims, layered briefing (Sat 12 Dec; user)

The user approved the "Knowledge layer: step 2" section of `docs/architecture.md`: "onaylıyorum,
koda geç". Every file is read once outside the agent loop with a cheap model and a USD cap per batch;
records are checked against the transcript and become `doc_<type>` SQL tables; the company model is
extracted from the customer's own org chart, policy and contacts; claims with code-set trust replace
`remember`/`kb_write`; each turn sees a capped customer card and task context instead of recent notes.

## D-031: How non-agent work and the coming roles appear in the world (Sat 12 Dec; user, on Claude's proposal)

Answers foundations §12.4. The user: "evet, intake topunu ekle sonra 3. adıma geç". Intake (ingestion)
is shown as its own ball in the data room, active while it reads and calm when all files are read.
Ephemeral workers (step 3) appear as small balls next to their task and leave when they hand back their
result. The overseer (step 5) is one distinct ball at headquarters. Intake is not an LLM agent; the
ball shows work the company does, not a colleague.

## D-032: Step 3 contracts accepted: common data model, detector registry, short-lived workers (Sat 12 Dec; user)

The user approved "Detectors and workers: step 3" in `docs/architecture.md`: "onaylıyorum, koda geç".
Each customer's tables are mapped by a model onto canonical views (`cv_<entity>`) that code checks
before use; detectors are data (one SQL each over `cv_*` and `doc_*`, parameters in the seed) and open
cases for the account lead after ingestion, mapping refresh and daily, at most 15 new per run;
`spawn_workers` runs one to five read-only workers in parallel inside the caller's turn, capped in
steps and USD, with cited quotes checked in code; workers are not agents.

## D-033: Evals, step 4 (Sat 12 Dec)

Accepted the step-4 contract in `docs/architecture.md` ("Evals: step 4"): hard checks in code,
scores never pooled across evaluator versions, two judges (mail, finding_supported) used only
once calibrated (TPR and TNR at least 0.8 on at least 20 items per label), money-weighted
benchmark with precision checked in code, detectors scored against the answer key, an outcome
funnel. Labels: the user chose not to label by hand. The 34 human draft decisions from run 1
stay `human`; Claude Code labels the rest as `dev-review`, reading the sources the judge does
not see; code makes `mutation` negatives; `outcome` labels from what happened afterwards take
over with time. In the demo this is said as it is, never as human labelling. The overseer
(step 5) monitors evals and raises alarms but may not change evaluators, rubrics, gold sets or
labels (user: "evet, öyle güncelle ve koda geç").


## D-034: First judge tuning round: checker-v4 and finding_supported v2 go live (Sat 12 Dec; user asked to tune, then commit)
Tuned on the dev half only, measured once on the held-out half (199 mail items, 89 case items; dev-review labels
by Claude Code subagents, run-1 human decisions, code mutations, outcomes). Mail mutations now change only a figure
that also appears in the case or thread (one the checker can see), so checker-v3 was re-measured on the same set.

| Judge | catches bad (TPR) | passes good (TNR) |
|---|---|---|
| mail checker v3 → v4 | 0.92 → 0.83 | 0.41 → 0.70 |
| finding_supported v1 → v2 | 0.98 → 0.92 | 0.57 → 0.75 |

Neither reaches the bar (0.8 on the lower bound), so per D-033 judge scores stay out of reports and the checker
keeps blocking. v4 is taken because it blocks far fewer good mails, which costs the team real time. Known cost:
on review-labelled bad mails (n 11, mostly repeat questions and stacked asks) v4 catches 3, v3 caught 9; those are
exactly the mails that annoy Acme's staff, so they are the next tuning target. The `mid` model tier was tried for
the checker on dev: same accuracy at ten times the cost, so the checker stays on `junior`
(`MAIL_CHECKER_MODEL` overrides it).

## D-035: Fewer repeat questions, decisions first, late-confirmation detector redefined (Sat 12 Dec; user asked to fix repeats and work down the list)
- **Repeat rule clarified, labels re-reviewed.** Asking again for something the counterpart gave, or said it
  cannot give before a date or condition that has not come, is a fail, also with a firmer deadline. The 97
  review-labelled good mails were re-reviewed under that rule by fresh subagents that did not see any judge
  verdict: 17 became fails, all repeats. Run-1 human approvals are kept, though some approve asks (who is
  authorised) that a later human-driven rule (D-028) forbids.
- **checker-v5 live.** It writes the counterpart's last reply before judging repeats. Held-out: catches 68% of
  real bad mails (v4 36%), passes 47% of good ones (v4 62%). Taken because a blocked mail is rewritten while a
  repeat that goes out costs the customer's patience. Still not calibrated.
- **Charter:** move a case to a decision as soon as the finding is evidenced (a supplier's pending review is
  an option's fact, not a reason to wait); accept a date or condition the counterpart gives and do not ask again
  before it.
- **confirmation_later_than_requested** now compares the confirmed date with the date the system plans with
  (promised, else requested) and counts only the late lines: 4 findings instead of 21. Findings that vanished
  are noted on their cases; the owner decides (no closing by code).
- Resend is on the Pro plan; provider quota guard raised (`MAIL_PROVIDER_DAILY_QUOTA=1500`).

## D-036: Six more detectors, contract expiry fixed, two portable case types (Sat 12 Dec)
Written by a subagent that never saw the answer key, from general procurement checks and the data's shape:
cancelled_but_received, receipt_without_order, stock_below_safety, incoterm_mismatch (full Incoterms list, a
confirmation rejecting the ordered term, contract in force), drawing_revision_mismatch (confirmed revision vs
the released one from engineering changes), late_delivery_penalty_unclaimed (rate, unit and cap read from the
clause). contract_expiring no longer trusts documents marked draft/redline/unsigned and prefers the term clause
over price rows. New case types `terms_mismatch` and `stock_shortage` (registry version 2). Score against the
key after the run: recall 0.30 → 0.60, money-weighted 0.26 → 0.64. Still missed: notices that were never sent,
supplier status conflicts, stale trackers, lots failed but used, and two checks that exist but find nothing in
this data (cancelled-but-received, stock below safety). Not chased by looking at the key.
Known limits: incoterm and drawing amounts are the affected line values (the real cost is not in the data);
"unclaimed" means no claim record exists, since the data holds none.

## D-037: The overseer, and case owners per supplier (Sat 12 Dec; user)
Step 5 contract accepted with the two proposed choices: the overseer model decides staffing within code
caps, and case owners are per customer and supplier. The overseer is one company-wide agent (template
`overseer.md`, senior) woken by code on load (an owner over 15 open cases or due work older than 2 h),
stalled cases (24 h), eval alarms, idle owners and a 6-hourly review. It staffs with `staff_supplier`
(template-only hire, cases and threads move with it), releases with `release_owner`, and changes agents'
configs only after an experiment of exactly that change. No agent may create, change or run evaluators
(D-033 enforced in code). Contract: `docs/architecture.md`, "Overseer: step 5".

## D-038: Decision requests to one person go out as one numbered list (Sat 12 Dec; user)
With case owners per supplier, one decider got 10 decision requests from 5 agents in 40 minutes. Now each
request is checked alone, then waits up to `DECISION_BATCH_MINUTES` (30) for others to the same person
and goes out as one mail: numbered items, each with its own options, answered as "1 A, 2 B". A request
due within `DECISION_URGENT_HOURS` (4) or a full list (5) goes at once. Every owner with an item is woken
by the reply and records only its own item. Off when real sends need the founder's approval.

## D-039: Closable questions, and outcomes we enforce (Sat 12 Dec; user)
Why nothing resolved: simulated suppliers answer within minutes but only when written to (1 of 78
inbound unprompted, none with attachments) and defer open-ended asks ("checking the archive, will
revert 16 Dec"); agents asked for archives and reviews; case types had no outcome we can carry out
alone; 7 of 135 turns in a day tried to close. Changes: the charter asks the supplier one question that
can be answered now (yes, no, a number, a date) and that would close the case, writes on the promised
date because counterparts do not come back alone, and carries out a decider's "hold our position" with a
notice and a close. Case types v3 add `contract_price_enforced` and `charged_back` with proof
`decision_and_notice` (recorded decision plus our supplier mail after it). The funnel counts resolved
by supplier, enforced and decision separately (funnel version 2), so enforcement does not pass as
supplier agreement. Measured on the live funnel; no offline experiment exists for the charter yet.

## D-040: Absent deciders, money per currency, redefined detectors (Sat 12 Dec; user)
- No decision request goes to someone whose last mail to us (within 21 days) was an automatic reply; a
  pending request whose decider answered that way is closed as redirected when the owner re-routes it.
- Money at stake and money closed in `runtime/outcomes` are per currency (they were summed across currencies).
- A detector case is noted "condition no longer in the data" only if the same detector definition that found
  it no longer finds it; notes written across a redefinition (D-035, 17 cases) are withdrawn.

## D-041: Overseer clock survives restarts; reviews run the experiment loop (Sat 12 Dec)
The overseer's wake times lived in memory (lost at every restart), every wake reset the 6-hourly review
timer (so with hourly load wakes the review never came), and the same overloaded dedicated owner woke it
again and again with nothing to do (four "no change" turns). Now the clock is read back from the
`overseer.woke` event log, the review keeps its own timer from the overseer's hire, and a load wake
repeats only when the set of overloaded owners changes or work waits past the limit. The template tells
the periodic review to pick the role whose spend or failures stand out and run one experiment on it.
Judge gold labels are produced by a `gold-labeler` subagent (`.claude/agents/gold-labeler.md`), stored
as `dev-review`, never as human.

## D-042: Calibrate only on faithful inputs; two blind labels settle hard items (Sat 12 Dec)
checker-v5 looked too strict (held-out TNR 0.61, 0.27 on human-approved drafts). Splitting by input showed
why: on inputs the checker really read in production it passed 88-91 % of good mails; on inputs rebuilt
afterwards (old drafts, checks before inputs were stored) only 37-45 %, because a rebuilt input shows the
case card as it is now, with replies that came later, which read as "repeats". Calibration now skips
rebuilt inputs and items whose blind second label (a fresh gold-labeler on the 43 judge-label
disagreements) differed from the first (8 of 13 human-labelled drafts, 3 of 4 stored items). Result on
faithful items: checker-v5 held-out TPR 0.835, TNR 0.879 (dev 0.846 / 0.925); not calibrated because only
7 real bad mails have faithful inputs (the bar needs 20 on real labels, D-041 rule). No checker-v6: tuning
on this would fit noise. Next: keep adding production checks to the gold set and label them blind.

## D-043: Shortage Radar and Negotiator, step 6 (Sat 12 Dec; user)
Contract in `docs/architecture.md`, "Shortage Radar and Negotiator: step 6" (workstream I). The user
approved its four choices: (1) a separate `product` entity carries the standing build rate and the
standard cost, beside `production_plan`, `bom` and `inbound_shipment`; (2) a shipment that matches open
order lines moves their arrival to its ETA instead of adding quantity, so nothing counts twice; (3) the
negotiation mandate is a structured price ceiling on the chosen decision option, the offer is declared
on the mail, and a hard check in code refuses an offer above the ceiling; (4) Shortage Radar
(`stockout_projection`) first, then Negotiator. Part 2 touches `runtime/autonomy.py` and
`runtime/decisions.py` only after the main session's checker-v6 work, by agreement.

## D-044: Decision options are outcomes (Sat 12 Dec; user)
Reason: of 39 decided cases, few closed. Agents put "wait / keep collecting evidence / review again on a date"
to the decider, the decider picked it, and nothing followed (most decided cases had no supplier mail after
the decision). User: "evet uygula, sonra canlıya al". Now every option in `request_decision` names a
resolution of the case's type (`resolution`), refused in code otherwise; a later look is the agent's own
schedule. After the reply the agent carries the option out in the same turn and closes with that
resolution once its proof exists. Negotiation options: hold = `rejected_contract_held`, up to a ceiling =
`negotiated`, accept = `accepted_per_clause`. Commits 6c0b8a4, e60d647.
Also live on the same day, without a new decision: Negotiator part 2 (098fc40, D-043), plan-horizon
wording and `max_days_past_plan` 14 for `stockout_projection` (e5b0b70; user confirmed 14), calibration
status reads held-out runs only (a99817c), hired case owners follow their role template on startup
(9361c88; before this the Negotiator template never reached the four live owners).

## D-045: No long sits; the overseer reviews hourly (Sat 12 Dec; user)
User: "kendilerine uzun bir bekleme süresi koymamalılar ... en geç 10'da işleyen bir sistem görmek istiyorum".
23 cases sat in `executing` on decisions made before D-044 whose chosen option only approved more waiting
("evidence-only checks until 13 Dec 10:00", "check at 15:00"), each scheduled hours ahead. Now: an agent's next
look at a case is at most `CASE_MAX_WAIT_MINUTES` (30) ahead; later times are brought forward, not refused, and a
counterpart's date stays as wait_reason (the charter still forbids asking them the same question before it, but
the wait must be used to close on evidence or put an outcome choice to the decider). `continue_later` and the
decision-request follow-up use the same cap. The case card flags a decided request whose option names no
resolution and tells the owner to close on the evidence or ask again with outcome options. The overseer's
periodic review runs every hour (`OVERSEER_REVIEW_HOURS=1`, was 6). On the restart (16:33 CET) the 42 open cases
scheduled more than 30 minutes ahead were brought forward to now (one-off, by hand).

## D-046: A case is shown as a flow in lanes, not a replayed story (Sat 12 Dec; user)
User: cases and mails live in separate places, so nobody can follow who did what with whom and why, and
"follow this case" explains nothing. Opening a case now shows one sheet: on top where it stands (outcome and
proof, or what it waits for, next action and open items), what it affects and how it started; below, a chart
where time runs left to right and each of our agents has its own row (the data side, the checks, the
customer's people and the suppliers one row each), with a line from every act to whoever it reached. Each
kind has its own card (a mail is an envelope, a decision request shows its options, a decision the letter
chosen, a stopped mail a stamp); the sheet scales up on wide screens. The user rejected the first, vertical
version ("hala hiçbir şey anlamıyorum"): too small, kinds not distinguishable. It includes what the old story left out: detector findings, the Document
Controller's files, workers, every mail the mail desk or the checker judge stopped (with reasons), passed
checks on each mail, decision options and the recommendation against the choice. Each node opens a drawer
with the full text and each turn's own summary as the "why". Backend `GET /api/runtime/cases/{id}/flow`
(`app/runtime/caseflow.py`); frontend `web/src/ui/CaseFlow.tsx`. The old StoryView (3D path replay) is
removed; the timeline endpoint stays.

## D-047: Outcomes the supplier must deliver close only on the supplier's evidence (Sat 12 Dec)
After D-045 the owners closed 8 late-order cases as `expedited` seconds after mailing the supplier "please
expedite", on the decision alone (proof `either`); both suppliers who answered refused ("we will not make any new
freight arrangements", date unchanged). Asking is not an outcome. Case types v4: resolutions the supplier must carry
out or accept (`expedited` in both types, `split`, `negotiated`, `renewed`, `renewed_with_changes`,
`short_extension`, `partial`, `sorted_at_supplier_cost`) need evidence (an inbound mail of the case, a file or a
row); our own position enforced (`rejected_contract_held`, `returned`, `scrapped_and_claimed`, `claimed`) needs
decision and notice, like `contract_price_enforced`. Data fix on the live company: the 8 cases were reopened as
awaiting the supplier; 3 earlier closes (#4, #14, #64) had their notice sent after the decision and stay closed
with the notice id added to their proof.
Same session: the detector no longer reopens a case the owner closed with a corrected amount (it compares with its
own last reported amount; #57 had been reopened four times), and the overseer clock no longer counts unread
reports as pending wakes (it had stopped waking).

## D-048: "Do nothing" is an outcome: no_action (Sat 12 Dec; user)
Every decision request adds "Do nothing" as the last option, but it named no resolution, so a decider who chose it
left the case in `executing` with nothing to close it (the account lead and the overseer both reported it). Now
"Do nothing" carries the generic resolution `no_action` (proof: the recorded decision), valid for every type.
`close_case` accepts `no_action` only when the decider's chosen option was "Do nothing" (older requests are matched
by the action text); `record_decision` tells the owner to close at once without mail; the case card says the same
for older decisions. `no_action` counts as resolved but adds nothing to money closed.

## D-049: The value scorecard replaces money as the headline (Sat 12 Dec; user)
User: "yapılan işin değeri illa para ile ölçülmek zorunda değil ... karneyi ürüne ekle, maili şimdilik atma".
Research (docs/value-scorecard.md): finance distrusts procurement money figures, and our cases are supply
assurance, measured in the industry by Odette/AIAG LK03 terms (problem notification, responsiveness, production
disruption). `GET /api/runtime/scorecard` (`app/runtime/scorecard.py`) returns seven measures from the database:
warning lead time, detection precision, time to resolution (with first mail and decision latency), supplier
responsiveness, outcomes by what proves them, buyer effort per case with model spend, disruption avoided. Each says
what it needs when only the customer can give the figure (no baseline yet; disruption avoided is empty until the
line-stop cost is known). The Now panel shows it under the company plan; the plan's money line is relabelled "at
stake in resolved cases". The mail asking Acme for the two baselines is not sent yet (user).

## D-050: Pending decisions wait for their reply, then get chased or re-routed (Sat 12 Dec; user)
At 17:41 CET 18 decision requests were pending, 15 to one decider who answered about 10 of 13–16 mails an hour.
Overdue ones were neither chased nor re-routed (one since 07:49 on an out-of-office reply, one answered with a
request for more), while owners woke every 30 minutes only to rewrite the next action, which the idle guard
counted as progress. Now: a case whose decision request is pending and not yet due does not wake its owner (the
reply does). Once due, the case card says what the request needs, read from its thread: follow up once, then send
it to the deputy or manager (`who_decides`); after an automatic reply, re-route; after a reply that is still open,
record it, redirect, or answer and ask again. A new `request_decision` replaces the pending one in those three
states (stored as redirected). The idle guard ignores changes to the next action's text and time.

## D-051: Business model and current pricing (Sat 12 Dec; user)
(D-051 to D-053 were committed in parallel as D-045 to D-047 (commits ba682c7, d159c4a, 5f3ef1d) and
renumbered at the merge; the user chose to keep the case-work numbers.)
The user accepted the pricing in `docs/pitch/business-model-research.md`: a monthly fee per plant by
spend under management (Starter up to EUR 20M at EUR 2,000; Growth EUR 20–75M at EUR 4,500; Scale
EUR 75–200M at EUR 8,000; Enterprise custom), plus 15% of verified recoveries capped at the annual
fee; entry is a free one-week leakage scan, then a 60-day pilot paid only by the success share (20%).
The pitch opens with money and time savings; line-stop risk is the upside. No email to the Head of
Procurement about her cost of contract drift (user: "dont send email"). Name and brand stay open (Q-041).

## D-052: Business model refined (Sat 12 Dec; user, on Claude's proposal)
Refines D-051; prices unchanged. In `docs/pitch/business-model-research.md`: (1) recoveries are billed
only when the money is in (credit note, corrected invoice or payment), not at the decision; (2) the 15%
share also covers negotiated savings against the contract price for the first 12 months, both kinds
together capped at the annual fee; Negotiator and Shortage Radar are included from the Growth tier, line
risk is not billed per event; (3) time is pitched as capacity ("the next buyer you do not have to
hire"), not as a cost cut; (4) tiers carry a supplier limit (25 / 75 / 250), whichever limit is reached
first sets the tier; (5) a 12-month contract follows the pilot; the scan runs on read-only exports.
Industry figures are presented as estimates. User: "evet dokümana işle ve pushla".

## D-053: No sourcing of new suppliers in the offer (Sat 12 Dec; user)
The product does not scout or source new suppliers. The Scale tier is everything in Growth for larger
plants (higher spend and supplier limits), not Growth plus sourcing. Corrects D-052's tier table.

## D-054: Human in the loop in the case panel (Sat 12 Dec; user, after Lio's feedback)
Lio (Sat evening): the system is good, but the human should be in the loop better: approve mail once it has passed the
checks instead of it going out on its own; when a person changes a mail, the system should learn what it got wrong
(evals and agents improve); decisions should be asked of the person. Their worry: losing touch with the system, and
something they would not approve reaching a supplier or the customer. The user: keep the rest automatic, put it in the
case panel so the person never approves without context, and show what waits for them case by case.
Built (contract in `docs/architecture.md`, "Human in the loop: the case panel"): a hold policy per mail intent after
every check (binding and asking mail waits, status requests and plain replies go; offers always wait); edit, send or
stop in the case sheet with a reason; each verdict becomes a `human_review` score, a `checker_agrees_with_human` score,
a human-labelled gold item and, for real corrections, a `guidance` rule every agent and checker-v6 follow (removable);
decision requests wait in the panel (`DECISION_CHANNEL=app`) and are decided there or sent to the named decider by
mail; stuck cases ask for a line. Autonomy is earned per intent on the visible record and given or taken back by the
person.


## D-056: Deciders teach us what to ask them; urgency comes from the data (Sat 12 Dec; user)
User: lighten the Head of Procurement's load, "hiçbir şey hard coded olmasın, agentlar bunu anlayacak, araştıracak
ve öğrenecek". At 18:00 she had 72 of 98 decision requests (73 %), chose our recommendation in 57 of 64, and got
them one by one (13–16 an hour). The customer's policy routes every action without a rule to her as an exception,
so routing to her was policy-correct; the load came from asking her what commits nothing and from forgetting what
she said. Her replies repeat standing guardrails ("pursue the no-cost splits ... any spend or date change comes back
to me"). Now:
- After a decider's reply is recorded, a small model (`standing-v1`) reads it for standing instructions; each needs
  the decider's own words, checked in code against the mail, and is stored as a `guidance` claim about that person
  (trust customer_staff, source the email), so it can be superseded like any knowledge (`app/runtime/delegation.py`).
- `who_decides` shows, next to the written rule, the person's load from the database (waiting, overdue, asked and
  answered in the last hour, median answer time, past redirects) and what they told us about being asked; the
  exception route says what an exception is.
- Charter: ask a decider only for what commits the customer (money, price, an accepted date or quantity, a contract
  term, a claim, a supplier change, a risk); no-cost supplier asks are the agent's own work; act within what the
  decider allowed, cite that mail, and bring the rest together.
- A queued request is urgent (goes out before the batch window) when the case's own need date is close, not when
  the asking agent set a near due time (that made every request urgent and defeated batching).
Measured on: the decider's share of requests, requests per hour to them, and requests per case.

## D-055: "Stop asking me" per case, supplier, person, agent or customer; decisions keep going by mail (Sat 12 Dec; user)
User, after D-054 went live: "kararlar panelde beklemesin şimdilik gitmeye devam etsin" — the live company runs with
`DECISION_CHANNEL=mail` and `decision_request` set to send after the checks (set_by human). And: a button for "this
case / supplier / customer / person / agent no longer needs human direction", because agents learn and a person may
judge an easy job safe. Built as standing grants (`autonomy_grants`, contract in `docs/architecture.md`): given from
the draft card while approving (each scope shows its record) or from the case sheet, listed and revocable in the
"For you" panel. Checks still run; price offers still wait.
Follow-up (same evening): a person's standing instructions are merged by a model into at most
`DELEGATION_KEEP` (8) once they pile up (`standing-v2`): permissions and named owners first, then what must come back,
then what to bring; every merged instruction keeps the decider's quotes, checked in code against the lines it
replaces, and the old ones are superseded, not deleted. A first merge prompt folded the permissions into general
sentences and was reverted. Backfill over the 86 recorded replies: 98 instructions, merged to 8 for the Head of
Procurement and 7 for the senior buyer.

## D-057: A grant releases waiting mail and lets the agents decide in its scope (Sat 12 Dec; user)
Extends D-055. User: "bekleyen taslaklar gelsin, yetki verince hemen gitsin. Yetkiler mailler ile sınırlandırılmasın,
ben yetki verdiysem daha otomosyana kayabilir." When a person grants a scope (case, supplier, person, agent,
customer), the held drafts it covers go out at once, each after the hard checks and the checker run again on it (one
that fails stays held). Inside a granted scope a decision request asks nobody: the agent's recommended option is
recorded as the decision (`approvals.channel = 'auto'`, `decided_by = 'grant:<id>'`), shown on the case as "decided
itself", and carried out like any decision. Price offers still always wait (drafts now remember `offer`). Decision
requests already out by mail are left to their deciders. Answers Q-051 and Q-052.
Follow-up 2 (user: "evet, kural öğrenmeyi düzelt ve yeniden birleştir", 19:00): `standing-v3`. Learned person rules
reach checker-v6 unattributed, and "X owns the supplier conversation / wants to see messages" was read as "route
supplier mail through X", blocking supplier mail (fail rate about 24 % before, 60 % after). Learning and merging
now carry how our team works (own inbox, a person on the customer's side approves committing mail, an instruction
limits what we agree to, not what we ask or chase), ownership is written as "owns; reviews our mail in the approval
step", and every person's lines are merged whenever new ones arrive (not only above `DELEGATION_KEEP`). Live rules
re-merged: Head of Procurement 8, senior buyer 8, logistics planner 7, quality 3.

## D-058: Unblocking waits: questions are chased, a checker change wakes stopped mail, rights can be reserved; 10-minute pace

User, Sat 12 Dec ~19:30 ("evet, üçünü de yap, Legal'ı Maren'e sorabilir"; "30 dk çok ... bikaç saatimiz kaldı").
A review of the 28 open cases found waits that came from the system itself:
- A question to the customer's people (not a decision request) had no follow-up: questions to the senior buyer sat
  unanswered for two hours. The case card now says, for a `question` thread whose last mail is ours: follow up once
  after `CASE_QUESTION_FOLLOW_UP_MINUTES` (live 20), then ask someone else who would know; an automatic reply means
  ask someone else now (`cases.question_hint`, same shape as D-050's `pending_hint`).
- Decided cases sat because the checker had stopped the mail that carries the decision out, and the owner then waited
  on the operator. When the checker version changes, startup wakes the owner of each open case whose last check
  failed under another version, once per case and version (`runtime/recheck.py`, event `mail.recheck_woke`).
- The late-delivery penalty type could only end `claimed` or `waived`; the Head of Procurement wants "not claimed now,
  rights kept, internal position until Legal and the facts are reviewed". Case types v5 add `rights_reserved`
  (proof: decision) to that type.
- Legal: six open cases wait on a Legal review and no Legal contact exists in the customer's data. The user allowed
  the agents to ask the Head of Procurement for it (an ordinary question; no code change).
- Pace: `CASE_MAX_WAIT_MINUTES` 30 -> 10 (decision follow-ups follow it), since the customer's people answer in about
  five minutes and the hackathon ends tonight. Costs about USD 1–2 an hour more in wakes of waiting cases.

## D-059: Decision-request mail waits for a person's approval in the panel

User, Sat 12 Dec ~20:15 ("evet, kararlar panelde onay beklesin"). The `decision_request` autonomy policy stays on
hold (set in the panel at 18:55): every decision request an agent writes is recorded and shows in the case panel,
and its mail goes to the decider only after a person on the customer's side approves the draft; the request can also
be decided right there. `DECISION_CHANNEL=mail` stays (an approved request still goes by mail). Code follow-ups the
hold needed: a held request leaves the batch queue without crashing it (e77a6ce), and an approved held mail links
every request it carries to its thread, so a reply by mail is recorded against them (8b12b4b).

## D-060: Money counts only when it comes back; the plan shows cases by state, not gains

User, Sat 12 Dec ~20:00–20:20 ("evet, üçünü de yap" to the money split; "Kazanç yoksa da panelde kazanç diye
göstermeyelim. Açık kaseler kapalı caseler, bir şeye bağlı yada izlenmesi gereken caselar..."). Found: no closed case
ended in a supplier-confirmed result; price, claim and chargeback cases had closed on our own notice, and the panel
summed the amount at stake of resolved cases as if won. Built by the "Uygulamada kalan işler" session, reviewed and
committed by the main session:
- Case types v6: money that must come back closes only on the supplier's own evidence (`recovery`), or for our
  claim on decision + notice + their evidence after it (`notice_and_recovery`), with `recovered_amount` (capped at the
  amount at stake, checked against the source text). A refused or ignored claim ends only by a decision
  (`rights_reserved`, now also on price and shortfall types, accepted once, waived).
- `runtime/money.py`: ledger at risk / claimed / recovered per currency; `reopen_unrecovered` reopens cases closed on
  our notice alone (old proof and summary kept in the evidence).
- A late order's amount is its exposure (the projected stock-out shortfall of its parts), not the order value.
- Plan panel: cases by state (being worked; waiting on customer, supplier or data; to watch; closed by supplier
  evidence, our position, decision, do nothing, dropped). "Recovered, supplier confirmed" shows only when above zero.

## D-061: A late order whose goods already left the supplier is watched, not chased

User, Sat 12 Dec ~20:20 ("1, 2 ve 3 ü yap"; item 3: ask "can this still be recovered?" before chasing), and
"bir şeye bağlı yada izlenmesi gereken caselar" for the plan. The detector run now reads the shipment data: an order
whose every part is on shipments that departed (ETD on or before today), with none still to depart and the shipped
quantity covering the open quantity where the data states it, is marked handed over. Such a finding opens as a case
in the new waiting state `watch`, sleeping until the arrival date (the 10-minute wait cap does not apply to it); an
open case moves to `watch` too, except while it waits on a person at the customer (then the owner is told, and sets
`watch` once that is settled). Shipments that name no part do not count as covering one (no guessing). New
terms-mismatch findings carry no amount (a difference in terms is not money at risk until someone prices it). The
one-off revaluation of open cases from D-060 lives in `detect/revalue.py` ("Uygulamada kalan işler", applied
20:4x on 12 cases).

## D-062: A supplier's own date is not chased before it

User, Sat 12 Dec ~21:10 ("evet, ikisini de yap"). Found at 21:03: 30 of 33 case wakes since 20:00 sent nothing
(about 2 USD), because the 10-minute wait cap (D-045, D-058) woke cases whose suppliers had promised Monday. Now a
case waiting on a supplier, with the supplier's date in its words in wait_reason, sleeps until that date, at most
`CASE_SUPPLIER_DATE_MAX_DAYS` (default 4); the supplier's reply still wakes the owner at once. Waits on people at
the customer, on data, or without a stated date keep the short cap. Replaces the supplier part of D-045's "never a
long sit".

## D-063: Hand-steered cases are told apart; we stop leaving case hints

User, Sat 12 Dec ~21:20 ("evet, etiketle ve not bırakmayı bırakalım"), after asking whether we treat our own
interventions as human-in-the-loop. Tonight's case hints (#5, 7, 13, 23, 25, 26, 28, 56, 58, 65, 67) steered single
cases by hand; a result after one is not the agents' own. From now on the team leaves no case hints: when something
goes wrong, the cause becomes a general rule in code. The hint channel stays in the product (a customer person or
founder may use it), but its effect is visible: turns on a hinted case carry the Langfuse tag `founder-hint` and
`hinted_cases` metadata (`runtime/hints.py`), past hinted turns get a `founder_hint` score, and the plan's
`by_state.steered` counts closes after a hint apart from closes the agents reached alone.

Same commit, approved by the user via "Uygulamada kalan işler": a supplier's answer to our claim is quoted on the
case card; a refusal or dispute goes to the decider at once (escalate / accept / rights_reserved) instead of after
two follow-ups. For the world view: `decision.batch_sent` (approval_ids, thread or held draft) and
GET /api/approvals now gives `queued_at` and `thread_id`.

## D-064: The company learns from people's words in any mail and from its own experience

User, Sat 12 Dec ~21:35: "maren specific bir kural olsun istemiyorum. Uygulama öğrenmeli hem insan inputundan hem de
zamanla öğrendiği bilgilerden." Found: standing instructions were read only from replies to decision requests (86
mails, 24 rules); some 67 other mails from the customer's people were never read, so a "not another email trail, X
owns that" in an ordinary thread was lost. And agents recorded single events about suppliers, never the pattern.
- People's words (`delegation.learn_from_mail`, standing-v5): every non-automatic mail from a person at the customer
  is read once for instructions, including how they want to hear from us; quote-checked, `guidance` about the person,
  merged as before.
- Experience (`runtime/learning.py`, experience-v1): hourly, for each supplier or customer person with at least 3
  mails and 2 new ones since the last digest, a small model reads their latest mails, the median time they take to
  answer us and how cases with them ended, and writes up to 5 working patterns, each backed by their own words
  (code-checked). `behaviour` claims (agent_inference); a new digest supersedes the old. They reach agents through
  the case briefing (supplier and the person written to) and who_decides.
- Progress lives in the event log (`learning.read`, `learning.digested`); Langfuse generations
  `standing-instructions` and `experience-digest`. Nothing names a customer, person or supplier.

D-062 follow-up (21:45): the case code let supplier-dated waits sleep, but the agents still picked 30 minutes,
because the charter's Pace section said "your next look is at most 30 minutes away... their date is no reason to
sit". At 21:40, 17 of 18 case turns since the restart sent nothing. The charter now says a supplier's date is when
you look next; move the case before that only if you can another way; short waits stay for people at the
customer and for waits without a date.

## D-065: A decision on a refused claim must offer pursuing the money

User, via "Uygulamada kalan işler", Sat 12 Dec ~21:50. #22's request offered only keep the claim / accept / do
nothing after Boise refused. On a case whose claim went out and brought nothing back, request_decision now refuses
options that only keep or give up the claim: one option must end with the type's recovery resolution (escalation to
the supplier's management, a formal dispute, or the customer's legal review), with its effect and cost stated.

## D-066: A wait on the customer's people is event-driven, not polled

User, Sat 12 Dec ~22:00 ("evet, yap ve yeniden başlat"). At 21:55 the six cases waiting on people at the customer
(#1, 7, 13, 43, 56, 61) woke every 10 minutes to find nothing new, although their reply wakes the owner anyway. Now
a case waiting on the customer (or a decision) sleeps until the follow-up time of an unanswered mail of ours on the
case (`question_due`, CASE_QUESTION_FOLLOW_UP_MINUTES), or, when they gave a date or condition (wait_reason), until
then, at most `CASE_CUSTOMER_WAIT_MAX_HOURS` (default 4). Only a wait with no date and no open question keeps the
10-minute cap. The charter's Pace section says the same.

D-066 follow-up (22:10): the idle guard (scheduler.guard_idle_cases) pushed every case turn that changed no state to
30 minutes, which overwrote the supplier or customer date the owner had just chosen (#26, 51, 52, 55 set Monday and
were back at 22:3x). A chosen next look beyond the 30-minute push is now a decision, not an idle wake: kept, not
counted.

## D-067: Experiments end in a verdict computed in code; roles learn through playbooks

User, Sat 12 Dec ~22:00 ("deneylerin neden uygulanmadığını bul ... yönetici system prompt yeniden yazıyor'u da yapsak
iyi olabilir çünkü agentların öğrenip gelişmesini istiyoruz"). Found: the overseer ran 5 experiments (all "junior tier",
93 % cheaper each time) and adopted none, rightly: the quality scores rested on n = 1 or 2, because replayed old turns
mostly write no mail (the world has moved on), mutating tools were skipped in dry run so the production mail checker
never ran, and there was no verdict, only numbers. A rewritten system prompt would have been overwritten by the next
template sync. Built (contract in `docs/architecture.md`, "Experiments that decide, and role playbooks"):
- Experiments work the agent's open cases now, once per arm from the same state (idea from experience_ab, D-064),
  as Langfuse dataset `agent-cases/<agent>`; mail is rehearsed through every guard and the real gate, nothing sent
  or stored (`autonomy.REHEARSAL`); new scores `wrote_mail`, `mail_gate_pass`.
- `experiments.verdict`: adopt / reject / inconclusive / confirm_on_holdout from code checks, the mail gate and
  calibrated judges only, with a noise margin and n ≥ 5. update_agent accepts a measured change only after an adopt.
- Role playbooks (`role_playbooks`): learned rules per role, after the template prompt, kept across template syncs,
  inherited by new hires; tested and adopted only through the loop; refused when they name a case, order, amount,
  address, identifier or a known person, supplier, customer or agent (D-063, hard rule 2).
Not live yet: needs the user's word to commit and restart the API. First real run was stopped: the OpenAI account
answered 429 "account is not active" (billing) at 22:23.

## D-068: The product is Atem; the pitch video is a general product film (Sat 12 Dec; user)
User: "bizim ürünümüzün adı atem". The name is Atem (answers Q-041; filed as D-059 on branch `storyline`). The video is a general product pitch,
not an Acme story: a creative opening, then a short visual tour of the product, then Acme as the example, what Atem
did for Acme leading into the business model, then the pricing tiers in one table. Script:
`docs/pitch/pitch-script.md`.

## D-069: The pitch shows Acme's own business case with illustrative figures; Acme is on Starter (Sat 12 Dec; user; filed as D-060 on branch `storyline`)
User: use Acme's numbers instead of the EUR 100M example, invented figures that fit the case are fine, Acme is most
likely on the Starter tier. Script section 5 uses: spend EUR 18M, leakage stopped EUR 90k, buyer time back EUR 92k,
value EUR 182k, Acme pays EUR 31k (fee EUR 24k + share EUR 7k), about 6:1, payback about 2 months. These are
illustrative (Acme's spend and team size are not in its data), computed with the method in
`docs/pitch/business-model-research.md`, and kept apart from the measured product figures, which stay real.
