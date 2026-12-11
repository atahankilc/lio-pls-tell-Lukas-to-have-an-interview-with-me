# Lio Challenge: "Keep the Line Running" (CSEE x OpenAI Hackathon 2026)

We are a founding team building a procurement startup. First customer: Acme Corporation
(fictional automotive supplier, electric coolant pumps, Hamburg). We build a real agentic
product on Acme's real data and pitch it by video. We also compete in the Langfuse side
challenge (best use of observability and evals).

**Phase right now:** see `.claude/context/project-state.md`. The product idea is in
`.claude/context/vision.md`; do not assume anything that is not recorded there, in
`.claude/context/decisions.md` or in `docs/architecture.md`.

## Deadlines (Europe/Berlin)

| When | What |
|---|---|
| Fri 11 Dec 2026, 19:00 | Kickoff |
| Sat 12 Dec 2026, 23:59 | Hacking ends |
| Sun 13 Dec 2026, 17:00 | Demos and jury |

Times can change; the official CSEE schedule wins.

## Where things are

| Path | Content |
|---|---|
| `.claude/context/vision.md` | The product idea we steer towards, and how it is cut down. |
| `.claude/context/project-state.md` | Current phase, what is done, what is next. Read first. |
| `.claude/context/decisions.md` | Decision log (append-only, newest last). |
| `.claude/context/open-questions.md` | Things we do not know yet, and who can answer. |
| `.claude/context/providers.md` | LLM credits, provider policy, model choice. |
| `docs/architecture.md` | **Contracts for all code**: layout, path ownership, tables, tools, events, API. Read before coding. |
| `docs/workstreams/` | One brief per parallel session (B workspace, C management, D world, E mail). |
| `backend/`, `web/` | The application. `make api`, `make mock`, `make web`, `make test`. |
| `docs/challenge/` | Everything the organisers told us (Lio brief, kickoff deck, Langfuse challenge). |
| `docs/acme/` | The customer: company, people, suppliers, portal and API, email rules. |
| `docs/interviews/` | Log of every email exchange with Acme's team and suppliers. |
| `data/` | Local copy of the portal data. **Gitignored, never commit.** |
| `scripts/` | Setup and data-sync helpers. |
| `.claude/agents/` | Project subagents (see below). |
| `.claude/skills/` | `langfuse` (official skill), `checkpoint` (update the context files). |

## Hard rules

1. **The one rule of the challenge: agents do real work.** The product's AI reads, decides
   and acts. A dashboard on top of a spreadsheet is not enough.
2. **Nothing hardcoded, no mockups.** The product must run on real portal data and must
   handle data it has not seen (the portal syncs every few hours). Never special-case a
   specific PO, supplier ID, part number or file layout quirk as a constant. If a finding
   only works because we looked at the answer, it is a bug.
3. **Build for Acme, sell to everyone.** Acme is the pilot, not the product. Prefer
   designs the next manufacturer could plug in.
4. **Data confidentiality.** This repo is **public**. Portal data is for this hackathon only
   and must not leave the team: nothing from `data/` gets committed, pasted into docs,
   or published. Findings in docs describe patterns, not raw dumps. Real email addresses
   of Acme people and suppliers stay out of committed files.
5. **Secrets.** Keys live in `.env` (gitignored). Never print, commit or paste them.
   Do not read `.env`; scripts load it.
6. **Email is outward-facing.** Mail to Acme's team and suppliers is sent only from
   registered sender addresses and is logged in `docs/interviews/`. During development,
   ask the user before sending mail by hand. The product's own agents may send once the
   user has approved that flow.
7. **Coding agent policy.** Claude Code is the only coding agent on this repo. No Codex,
   Cursor agents or other AI tools write code here. OpenAI and Anthropic APIs are used
   only *inside the application* at runtime. Details: `.claude/context/providers.md`.
8. **Trace from the first LLM call.** Every LLM call in the app goes through Langfuse
   tracing from day one (use the `langfuse` skill; fetch current docs, do not code from
   memory). Evals are part of the product story, not an afterthought.

## Working conventions

- Keep the context files current. After any decision, new fact, or finished chunk of work,
  update the matching file (or run `/checkpoint`). A new session must be able to continue
  from those three files alone.
- A decision is only a decision once it is in `decisions.md`. Ideas and options go to
  `open-questions.md` until the user decides.
- Answers from Acme people are facts about the customer: log them verbatim in
  `docs/interviews/`, then lift the insight into `docs/acme/` or `open-questions.md`.
- Scope discipline: about 29 hours of hacking. Pick one pain, go deep. Push back on
  anything that widens scope without helping a judging criterion.
- Judging criteria to check work against: business case, technical depth, taste,
  real product. Langfuse: fit to our problem, real improvement. See `docs/challenge/`.
- Docs and code are in English. The user writes in Turkish; answer in Turkish.

## Parallel sessions

Several Claude Code sessions build at once in this same directory. If you were started
with a workstream brief (`docs/workstreams/<X>.md`), that brief plus
`docs/architecture.md` is your scope: stay inside the paths you own, do not commit, do
not edit the context files in `.claude/context/` (the main session keeps them), and end
with the report the brief asks for. The main session owns `backend/app/core/`,
`backend/app/runtime/`, docs and git.

## Subagents

| Agent | Use it for |
|---|---|
| `data-explorer` | Read-only investigation of `data/`: structure, quality problems, cross-source mismatches. |
| `jury-reviewer` | Critical review of a plan or build against the judging criteria and the hard rules. |
| `langfuse-analyst` | Reading traces, scores and costs in Langfuse and reporting failure patterns. |

## Tooling status

- Langfuse skill: installed at `.claude/skills/langfuse/`.
- Langfuse docs MCP: configured in `.mcp.json` (no auth).
- Langfuse project MCP: needs keys. Fill `.env`, then run `scripts/setup-langfuse-mcp.sh`.
- Portal data: synced to `data/acme-data/`. Re-sync with `make sync`.
- Postgres: `make db` (port 5433). Backend deps installed with `uv` in `backend/`.
