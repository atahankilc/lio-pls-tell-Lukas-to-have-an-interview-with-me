"""The one door to LLM providers. Every call in the app goes through `call()`.

    result = await llm.call(model="mid", system="...", messages=[...], name="triage")

`model` is a tier ("senior" | "mid" | "junior", mapped in settings) or an explicit
"provider:model" with provider `anthropic` (Messages API) or `openai` (Responses
API). Every call is a Langfuse generation with model, tokens and cost.

Neutral message format
----------------------
`messages` is a list of `{"role": "user" | "assistant", "content": str | [block, ...]}`.
The system prompt is the separate `system` argument. Blocks:

  user turns
    {"type": "text", "text": str}
    {"type": "image", "media_type": "image/png", "data": <base64 str>}
    {"type": "document", "media_type": "application/pdf", "data": <base64 str>,
     "filename": str (optional)}
    {"type": "tool_result", "tool_use_id": str, "content": str, "is_error": bool (optional)}

  assistant turns
    {"type": "text", "text": str}
    {"type": "tool_use", "id": str, "name": str, "input": dict}

`data` is plain base64 without a `data:` prefix and without newlines. Answer every
`tool_use` of an assistant turn with one `tool_result` in the next user turn, all
in that one message.

`tools` is `[{"name": str, "description": str, "input_schema": <JSON schema>}]`.

Continuing a conversation
-------------------------
`LLMResult.raw_assistant_message` is the assistant turn in this neutral format:

    {"role": "assistant", "content": [text / tool_use blocks],
     "provider_state": {"provider": "anthropic" | "openai", ...}}

Append it to `messages` as it is and call again, with either provider.
`provider_state` is opaque and JSON-serialisable. It holds what only the provider
that produced the turn can use (Anthropic thinking blocks, OpenAI reasoning
items). The same provider gets it replayed verbatim, which keeps the model's
reasoning across tool calls; the other provider ignores it and reads `content`.
If you edit an assistant message, delete its `provider_state`. Within one
conversation keep `system`, `tools` and earlier messages unchanged (append only):
Anthropic binds thinking blocks to the conversation that produced them. If they
are rejected anyway, the call is repeated once without them.

Structured output: pass `json_schema`; `LLMResult.text` is then the JSON string.
Objects in the schema get `additionalProperties: false` when they do not say.

Budget: `spend()` is the running cost per provider, `call_count()` the number of
calls, and `settings.max_llm_calls` (> 0) is a hard stop per process.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

from app.core.config import settings
from app.runtime import llm_anthropic, llm_openai, tracing
from app.runtime.llm_common import (
    LLMCallLimitError,
    LLMError,
    ProviderResponse,
    cost_breakdown,
)

__all__ = [
    "BudgetExceeded",
    "LLMCallLimitError",
    "LLMError",
    "LLMResult",
    "call",
    "call_count",
    "reset_counters",
    "resolve_model",
    "spend",
]

log = logging.getLogger(__name__)

BudgetExceeded = LLMCallLimitError  # the name the agent loop looks for

TIERS = ("senior", "mid", "junior")
PROVIDERS = {"anthropic": llm_anthropic, "openai": llm_openai}

# The SDKs retry rate limits (429), overload/5xx, timeouts and connection errors
# with exponential backoff, honouring Retry-After.
MAX_RETRIES = 4
TIMEOUT_SECONDS = 300.0

_clients: dict[str, Any] = {}
_spend: dict[str, float] = {"anthropic": 0.0, "openai": 0.0}
_calls = 0


@dataclass
class LLMResult:
    text: str  # concatenated text output
    tool_calls: list[dict] = field(default_factory=list)  # [{"id": str, "name": str, "input": dict}]
    stop_reason: str = ""  # "end" | "tool_use" | "max_tokens"
    model: str = ""  # "provider:model" actually used
    input_tokens: int = 0  # all prompt tokens, cached ones included
    output_tokens: int = 0
    cost_usd: float = 0.0
    trace_id: str | None = None  # Langfuse trace this call belongs to
    raw_assistant_message: Any = None  # provider-neutral assistant message to append to `messages`
    cache_read_tokens: int = 0  # part of input_tokens served from the provider's prompt cache
    cache_write_tokens: int = 0  # part of input_tokens written to the cache
    stop_detail: str = ""  # the provider's own stop reason, e.g. "refusal", "pause_turn"


# --------------------------------------------------------------------------- state


def spend() -> dict[str, float]:
    """Running cost in USD per provider since process start."""
    return dict(_spend)


def call_count() -> int:
    """LLM calls attempted since process start."""
    return _calls


def reset_counters() -> None:
    """Zero the call counter and the spend totals (tests, or a new budget window)."""
    global _calls
    _calls = 0
    for key in _spend:
        _spend[key] = 0.0


def resolve_model(model: str) -> tuple[str, str]:
    """A tier or "provider:model" as (provider, model id)."""
    spec = model
    if model in TIERS:
        spec = getattr(settings, f"tier_{model}")
    provider, sep, model_id = spec.partition(":")
    provider, model_id = provider.strip().lower(), model_id.strip()
    if not sep or not model_id or provider not in PROVIDERS:
        raise LLMError(
            f"Cannot resolve model {model!r} (-> {spec!r}): expected a tier "
            f"({', '.join(TIERS)}) or 'provider:model' with provider "
            f"{' or '.join(PROVIDERS)}"
        )
    return provider, model_id


def _client(provider: str) -> Any:
    """The provider's async client, created on first use and then reused."""
    if provider not in _clients:
        adapter = PROVIDERS[provider]
        key = getattr(settings, f"{provider}_api_key")
        if not key:
            raise LLMError(
                f"No API key for provider '{provider}': set {adapter.ENV_VAR} in .env "
                "(or point the model tiers at the other provider)",
                provider=provider,
            )
        _clients[provider] = adapter.make_client(
            key, timeout=TIMEOUT_SECONDS, max_retries=MAX_RETRIES
        )
    return _clients[provider]


def _take_call_slot() -> None:
    global _calls
    limit = settings.max_llm_calls
    if limit > 0 and _calls >= limit:
        raise LLMCallLimitError(
            f"LLM call limit reached: {_calls} calls made, MAX_LLM_CALLS={limit}. "
            "Raise it in .env or restart the process."
        )
    _calls += 1


# --------------------------------------------------------------------------- call


def _usage_details(provider: str, resp: ProviderResponse) -> dict[str, int]:
    """Langfuse usage: each token in exactly one bucket, provider-style key names."""
    usage = {"input": resp.input_tokens, "output": resp.output_tokens}
    if provider == "anthropic":
        if resp.cache_read_tokens:
            usage["cache_read_input_tokens"] = resp.cache_read_tokens
        if resp.cache_write_tokens:
            usage["cache_creation_input_tokens"] = resp.cache_write_tokens
    else:
        # OpenAI has no separate price for cache writes in our table: count them as input.
        usage["input"] += resp.cache_write_tokens
        if resp.cache_read_tokens:
            usage["input_cached_tokens"] = resp.cache_read_tokens
    return usage


def _cost_details(provider: str, cost: dict[str, float]) -> dict[str, float]:
    read_key = "cache_read_input_tokens" if provider == "anthropic" else "input_cached_tokens"
    out = {"input": cost["input"], "output": cost["output"], "total": cost["total"]}
    if cost["cache_read"]:
        out[read_key] = cost["cache_read"]
    if cost["cache_write"] and provider == "anthropic":
        out["cache_creation_input_tokens"] = cost["cache_write"]
    else:
        out["input"] += cost["cache_write"]
    return out


def _record(provider: str, model: str, name: str, agent_id: str | None, cost_usd: float) -> None:
    """Write the call to the money ledger (llm_calls). Never fails the call."""
    try:
        from app.core.db import session
        from app.runtime.models import LLMCall
        with session() as s:
            s.add(LLMCall(provider=provider, model=model[:100], name=(name or "")[:100], agent_id=agent_id,
                          cost_usd=cost_usd))
    except Exception:  # noqa: BLE001  accounting must not break the work
        log.warning("could not record the cost of %s", name, exc_info=True)


async def call(
    *,
    model: str,  # a tier ("senior" | "mid" | "junior") or an explicit "provider:model"
    system: str,
    messages: list[dict],  # provider-neutral: [{"role": "user"|"assistant", "content": str | list[block]}]
    tools: list[dict] | None = None,  # [{"name", "description", "input_schema"}]
    name: str = "llm-call",  # name of the generation in Langfuse, e.g. "extract-contract-terms"
    agent_id: str | None = None,  # who is thinking; None for system jobs
    effort: str | None = None,  # "low" | "medium" | "high"; None = the model's default
    max_tokens: int = 4096,  # cap on output, the model's thinking included
    json_schema: dict | None = None,  # ask for structured output matching this schema
    metadata: dict | None = None,  # extra Langfuse metadata
) -> LLMResult:
    """Make one model call, traced in Langfuse with tokens and cost.

    Content blocks in `messages` (provider-neutral, full description in the module
    docstring):
      {"type": "text", "text": str}
      {"type": "image", "media_type": "image/png", "data": <base64 str>}
      {"type": "document", "media_type": "application/pdf", "data": <base64 str>}
      {"type": "tool_result", "tool_use_id": str, "content": str, "is_error": bool}
      {"type": "tool_use", "id": str, "name": str, "input": dict}   (assistant turns)

    Append `result.raw_assistant_message` to `messages` to continue the conversation.
    Raises `LLMError` (missing key, bad model, provider error after retries) or its
    subclass `LLMCallLimitError` (`settings.max_llm_calls` reached).
    """
    provider, model_id = resolve_model(model)
    if effort is not None and effort not in ("low", "medium", "high"):
        raise LLMError(f"effort must be 'low', 'medium' or 'high', got {effort!r}")
    adapter = PROVIDERS[provider]
    client = _client(provider)
    _take_call_slot()

    trace_input: Any = tracing.render_messages(system, messages)
    if tools:
        trace_input = {"messages": trace_input, "tools": tools}
    gen_metadata = {"provider": provider, "requested_model": model, **(metadata or {})}
    if json_schema is not None:
        gen_metadata["json_schema"] = json_schema
    parameters: dict[str, Any] = {"max_tokens": max_tokens}
    if effort:
        parameters["effort"] = effort

    with tracing.generation(
        name=name,
        model=model_id,
        input=trace_input,
        agent_id=agent_id,
        metadata=gen_metadata,
        model_parameters=parameters,
    ) as gen:
        extra = {"name": name} if provider == "openai" else {}
        try:
            resp: ProviderResponse = await adapter.complete(
                client,
                model=model_id,
                system=system,
                messages=messages,
                tools=tools,
                effort=effort,
                max_tokens=max_tokens,
                json_schema=json_schema,
                **extra,
            )
        except asyncio.CancelledError:
            raise
        except LLMError:
            raise
        except Exception as exc:  # anything the adapters did not expect
            raise LLMError(f"{provider} call failed: {exc}", provider=provider) from exc

        used_model = resp.model or model_id
        cost = cost_breakdown(
            provider,
            used_model,
            input_tokens=resp.input_tokens,
            output_tokens=resp.output_tokens,
            cache_read_tokens=resp.cache_read_tokens,
            cache_write_tokens=resp.cache_write_tokens,
        )
        cost_usd = cost["total"] if cost else 0.0
        _spend[provider] = _spend.get(provider, 0.0) + cost_usd
        _record(provider, used_model, name, agent_id, cost_usd)

        assistant_message = {"role": "assistant", "content": resp.content}
        if resp.provider_state:
            assistant_message["provider_state"] = resp.provider_state

        if gen.active:
            update: dict[str, Any] = {
                "output": assistant_message["content"] if resp.tool_calls else resp.text,
                "model": used_model,
                "usage_details": _usage_details(provider, resp),
                "metadata": {
                    "stop_reason": resp.stop_reason,
                    "stop_detail": resp.stop_detail,
                    **({"notes": resp.notes} if resp.notes else {}),
                },
            }
            if cost:  # unknown price: leave cost to Langfuse's own model table
                update["cost_details"] = _cost_details(provider, cost)
            if resp.stop_detail == "refusal":
                update["level"] = "WARNING"
                update["status_message"] = "model refused"
            gen.update(**update)

        for note in resp.notes:
            log.warning("llm.call %s (%s:%s): %s", name, provider, used_model, note)

        return LLMResult(
            text=resp.text,
            tool_calls=resp.tool_calls,
            stop_reason=resp.stop_reason,
            model=f"{provider}:{used_model}",
            input_tokens=resp.input_tokens + resp.cache_read_tokens + resp.cache_write_tokens,
            output_tokens=resp.output_tokens,
            cost_usd=cost_usd,
            trace_id=gen.trace_id,
            raw_assistant_message=assistant_message,
            cache_read_tokens=resp.cache_read_tokens,
            cache_write_tokens=resp.cache_write_tokens,
            stop_detail=resp.stop_detail,
        )
