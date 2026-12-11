# LLM providers and budget

## Two separate roles, do not mix them

| Role | Who | Paid by |
|---|---|---|
| **Coding agent** (writes this repo) | Claude Code only | User's Claude Code plan, not the credits below |
| **Runtime LLM** (inside the application) | OpenAI API and Anthropic API | Hackathon and personal credits below |

No other AI coding agent (Codex, Cursor agent, Copilot agent and so on) writes code
here. OpenAI models appear only as API calls made by the application.

## Runtime budget

| Provider | Budget | Env var | Status |
|---|---|---|---|
| OpenAI | about $150 (hackathon credits) | `OPENAI_API_KEY` | Credits not yet received |
| Anthropic | about $100 (user's own credits) | `ANTHROPIC_API_KEY` | Available, key not yet in `.env` |

Total about $250 for roughly two days. The user has no preference which is spent first.

## Policy for anyone writing application code

- **Provider must be swappable.** Read the model and provider from config or env, never
  hardcode a model ID deep in the code. If one budget runs out, switching must be a
  config change.
- **Every call is traced in Langfuse** with model, tokens and cost, so spend per step
  and per provider is visible. That is also our budget monitor and feeds the Langfuse
  challenge angle "make it cheaper".
- **Cheap by default.** Use a small model for bulk work (parsing, classification,
  extraction over many documents) and a strong model only where reasoning quality
  matters. Cache results of document extraction; the portal says to cache downloads.
- **Evals cost money too.** LLM-as-judge runs over a dataset multiply calls. Estimate
  before running a judge over everything.
- **Do not burn credits in loops.** Any batch job over the dataset gets a limit flag
  and a dry-run on a handful of items first.
- If spend on either provider passes about 60% of its budget, tell the user.

## Models

Anthropic (current family): `claude-fable-5-2`, `claude-opus-5-5`, `claude-sonnet-5-5`,
`claude-haiku-5-5`. Check the `claude-api` skill for prices and parameters before use.

OpenAI (from web search snippets on 11 Dec 2026, **unverified** against the live pricing
page): `gpt-6.2-astra` (strong), `gpt-6.1-sol` (middle), `gpt-6-luna` (cheap). These
are the "astra / sola / luna" tiers the user mentioned. The price table is in
`backend/app/runtime/llm_common.py` and must be checked before OpenAI spend is trusted.
Tiers are mapped in `.env` (`TIER_SENIOR`, `TIER_MID`, `TIER_JUNIOR`), default Anthropic.

Older note: OpenAI model IDs and prices were **not recorded here on purpose**. Look them up in the
OpenAI docs or the account once the key exists (open question Q-009). Do not write
OpenAI model names from memory.

The OpenAI track sponsors the hackathon, so using OpenAI models visibly in the product
may matter for the main event's judging. Unknown; ask if relevant (see `docs/challenge/README.md`).

## Which provider does what

Undecided (Q-010). Record the choice in `decisions.md` when the stack is picked.
