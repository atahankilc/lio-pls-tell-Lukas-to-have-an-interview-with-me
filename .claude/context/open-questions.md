# Open questions

Move a question to "Answered" with the answer and source once it is settled. If the
answer is a choice we made, also add it to `decisions.md`.

"Ask" says who can answer: **user**, **data** (look in the portal data), an Acme person
by initials (MV, FB, RP, NB, CW), **Lio** (mentors on site), **Langfuse** (Annabell
Schäfer, on site Sat about 10:00 to 12:00), or **docs**.

## Logistics and rules

| ID | Question | Ask |
|---|---|---|
| Q-001 | Portal team "Atem" has two members. Does the second person need repo access, and do they also use Claude Code? | user |
| Q-002 | Video: required length, format, and where and when exactly to submit? Is the deadline the same as "hacking ends" (Sat 23:59)? | Lio / CSEE schedule |
| Q-003 | Is Sunday a live demo in front of the jury, or only the video? | Lio |
| Q-004 | Is a public GitHub repo fine for the code (data excluded)? | Lio |
| Q-005 | How is the Langfuse challenge submitted and judged (separate form, access to our project, part of the video)? | Langfuse |
| Q-006 | **Decided: D-029 (Resend Inboxes).** Email provider. Needs: send from an address registered in the portal, and read the replies. Researched 11 Dec: **Resend** needs a domain we own (DNS verify for sending, MX for receiving; free plan 100 mails/day and received mail counts). **AgentMail** gives instant `@agentmail.to` inboxes with no domain, threads and reply API, polling without a public URL; free plan 3 inboxes, 100 sends/day, adds a footer; its policy forbids cold outreach. Claude recommends AgentMail unless the user has a domain with DNS access. Mail goes behind an interface so the provider can be swapped. | user |

- **Q-044** Do the in-character inboxes remember earlier mails (across threads, or only the quoted
  thread), and do the organisers read or weigh the mail teams send? The brief and deck say nothing
  about either, only "Agent to agent, if you dare" and that talking to anyone does not change the
  data. Ask a Lio mentor on site. Until then: assume they can read everything, keep mail purposeful.

## Credentials and setup

| ID | Question | Ask |
|---|---|---|
| Q-007 | Langfuse region: EU (`cloud.langfuse.com`) assumed. Confirm when the account exists. | user |
| Q-008 | Langfuse project MCP auth: the docs page says `Bearer <secret key>`, the skill says Basic auth with public and secret key. The setup script tries Bearer first. Verify on first connect. | docs / test |
| Q-009 | Exact OpenAI model IDs and prices available with the hackathon credits. Do not guess; check the account once the key exists. | user / docs |
| Q-010 | Which provider for which job (agent reasoning, document extraction, judges)? Decide in the stack phase. | user |

## The customer (to learn in discovery)

| ID | Question | Ask |
|---|---|---|
| Q-020 | What is actually in the 400 files: formats, languages, joins? (Folder layout known, see `docs/acme/portal-api.md`.) | data |
| Q-021 | Which pain costs Acme the most money or time today? | MV, FB |
| Q-022 | What does the daily work of a buyer look like, step by step? Where does time go? | FB |
| Q-023 | How often does the line actually stop or come close, and why? | RP, FB |
| Q-024 | Which system is the source of truth for stock, orders and prices? Why do sources disagree? | NB |
| Q-025 | What may an agent do on its own, and what needs a human signature? Approval limits? | MV |
| Q-026 | What would they never accept from an AI tool? | all five |
| Q-027 | Which supplier documents and certificates matter for compliance, and are they tracked? | CW |
| Q-028 | Who would pay for this, from which budget, and what would make it an easy yes? | MV |
| Q-030 | Why does one supplier folder (SUP-0018) hold only 6 files when the others hold 55 to 70? Two suppliers cover castings. | data, FB |
| Q-029 | How do the six suppliers differ in behaviour (reply speed, reliability, language, format)? | data, FB, suppliers |

## Product (not started, parked until discovery is done)

| ID | Question | Ask |
|---|---|---|
| Q-040 | Concept is set (D-006). Which Acme pain is the company's first real job? Decide after data discovery (D-008). | user |
| Q-041 | Startup name and brand (business model decided, D-051). | user |
| Q-042 | Stack and architecture. | user |
| Q-043 | What is our eval story: what do we measure, on which dataset, and what improvement do we show? | user |

## Operations (step 1 run, Sat 12 Dec)

| ID | Question | Ask |
|---|---|---|
| Q-050 | **Superseded by D-029 (Resend).** The mail provider (AgentMail) caps a new account at 10 distinct recipients in its first 24 hours, 25 in its first week; the cap rises to 25 at 19:28 UTC on 12 Dec. Suppliers not yet written to cannot be reached until then. Wait, ask the provider for a raise, or add a second sending account? | user |
| Q-051 | When a person grants "stop asking me" for a scope (D-055), should drafts in that scope that are already waiting go out at once? Now they stay held until approved one by one. | user |
| Q-052 | The user's "kendin yap" idea: may agents also take easy decisions themselves (no decision request) in a trusted scope, and what makes a decision "easy" (amount, case type, reversibility)? Now grants cover mail only; decisions still go to the decider. | user |
| Q-053 | Turn decision requests back to the in-app channel (`DECISION_CHANNEL=app`, D-054) later? The user kept mail "for now". | user |
| Q-054 | Scorecard baselines (D-049): minutes an Acme buyer spends on one supplier problem today, and the line-stop cost or chargeback rate in Acme's customer contracts. Without them "vs baseline" and "disruption avoided" stay empty. One mail to Acme, held on the user's word ("maili şimdilik atma"). | MV, FB; user to release the mail |
| Q-055 | Who decides a matter while both the Plant Manager (out of office to 21 Dec) and the CPO are absent? Case #7 / request #14 is stuck since 07:49. The org chart and PP-07 deputies may answer it. | data (org chart), MV |

## Answered

- **Q-020** (what is in the files): answered by `docs/acme/data-map.md`.
- **Q-030** (one supplier with 6 files): new second source since Aug 2026 on conditional approval; three of its six POs are held awaiting approval. Source: explorer reports.
- **Q-024** partly: SAP figures are book stock, two PO exports exist because the interface changed mid-2025 (company profile). Why sources disagree in detail is still for NB.
- **Q-025** partly: approval policy PP-07 gives value limits per role; it is silent on agent delegation and price deviations. Still ask MV.
