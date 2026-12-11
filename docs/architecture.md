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
3. **Humans approve.** Agents may detect, draft, route and track. They never approve an
   order, release a supplier or accept a commercial change. That goes through the
   `approvals` table to a named person at the customer.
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
`kb_write`, `send_message`, `list_colleagues`, `open_case`, `update_case`,
`list_cases`, `get_case`, `request_approval`; a config's `tools` list names the extra
ones. Each turn the agent sees: its system prompt, the company charter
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
