# Project state

_Last updated: Fri 11 Dec 2026, around kickoff. Update this file whenever the state changes._

## Phase

**3. Build, in parallel sessions.** Concept, stack, first job and email provider are
decided (D-006 to D-015). Foundation is in place and tested: Postgres, core tables,
event stream with SSE, tool contract, agent registry, messaging, a dev-only mock world.

| Workstream | Owner | Status |
|---|---|---|
| A runtime (LLM layer with Langfuse, agent loop, memory, scheduler, case tools) | main session | agent loop, memory, base tools, scheduler (starts paused), runtime API done and tested with a scripted model; `llm.call` (Anthropic + OpenAI, Langfuse tracing) implemented and unit-tested; verified live on OpenAI (tiers map to gpt-6.2-astra / gpt-6.1-sol / gpt-6-luna) and in Langfuse (a real agent turn traced with cost, user and session); Anthropic path not run live (no key); OpenAI price table unverified |
| B workspace (files, DuckDB tables, documents) | separate session | running since Fri about 20:30 |
| C management (CEO, performance, evals, experiments) | separate session | running since Fri about 20:30 |
| D world (three.js) | separate session | running since Fri about 20:30 |
| E mail (AgentMail) | separate session | running since Fri about 20:30 |

## Done

- Repo structure, `CLAUDE.md`, context files, subagents.
- Challenge material extracted into `docs/challenge/` (Lio brief, kickoff deck, Langfuse).
- Customer knowledge base started in `docs/acme/` from the brief and the public API spec.
- Langfuse skill installed in `.claude/skills/langfuse/`; Langfuse docs MCP in `.mcp.json`.
- Portal walked through in the browser; pages, folder layout and contacts recorded
  (`docs/acme/portal-api.md`, `docs/acme/private/contacts.md`).
- Helper scripts: `scripts/sync-portal.sh`, `scripts/setup-langfuse-mcp.sh`.

## Blocked on the user

- [x] Langfuse keys in `.env` (EU), project MCP connected.
- [x] AgentMail key in `.env`.
- [ ] Inbox address (the `atem-lab` AgentMail inbox, adopted by session E) registered as sender in the portal.
- [ ] Explicit OK for the first real email (then `MAIL_DRY_RUN=0`). Session E reported Fri evening: mail module built (tools `send_email`, `reply_email`, `list_email_threads`, `read_email_thread`; poller wired into startup; 16 tests pass); live-verified only inbox setup and message listing; real send/reply/poll path untested.
- [ ] Anthropic key (not urgent; company runs on OpenAI).
- [x] Team registered in the Acme portal (team "Atem", 11 Dec 18:53).
- [x] Team token in `.env`; first sync done Fri 11 Dec about 19:06 (400 files).
- [ ] OpenAI credits redeemed; `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` put in `.env`.

## Next

1. Pick the first pain with the user. Then interview Acme's team with questions from the findings files. Re-run `scripts/sync-portal.sh` every few hours.
1b. Agree the stack, then scaffold the foundation and write the workstream briefs for parallel sessions.
2. Run `scripts/setup-langfuse-mcp.sh` and verify the project MCP connects.
3. Prepare interview questions per Acme person (`docs/interviews/README.md` has the plan).
4. Start ideation only after 1 and 3 have produced evidence.

## Not committed yet

Nothing in this repo has been committed. First commit is waiting for the user's go.
