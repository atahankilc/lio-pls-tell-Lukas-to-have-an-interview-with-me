"""Shared pieces of the LLM layer: errors, the adapter result, prices.

Nothing here talks to a provider. `llm.py` is the public door; `llm_anthropic.py`
and `llm_openai.py` are the two adapters.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any


class LLMError(Exception):
    """Any failure of an LLM call that the SDK retries did not fix.

    `provider` and `status_code` are set when the provider answered with an error.
    `retryable` says whether trying again later can help (rate limit, overload,
    network), as opposed to a request that is wrong.
    """

    def __init__(
        self,
        message: str,
        *,
        provider: str | None = None,
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.status_code = status_code
        self.retryable = retryable


class LLMCallLimitError(LLMError):
    """The process-wide `settings.max_llm_calls` budget valve is exhausted."""


@dataclass
class ProviderResponse:
    """What an adapter returns: the provider's answer in neutral terms."""

    text: str
    content: list[dict]  # neutral assistant blocks (text / tool_use)
    tool_calls: list[dict]  # [{"id", "name", "input"}]
    stop_reason: str  # "end" | "tool_use" | "max_tokens"
    stop_detail: str  # the provider's own stop reason / status
    model: str  # model id the provider reports
    input_tokens: int = 0  # uncached input tokens only
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    provider_state: dict | None = None  # opaque replay payload, see llm.py docstring
    notes: list[str] = field(default_factory=list)  # e.g. "effort dropped: unsupported"


# --------------------------------------------------------------------------- prices
#
# USD per 1 million tokens. `long` = (prompt-token threshold, input, output) for
# models that charge more for long prompts. Unknown model -> cost 0.0 and no cost
# is sent to Langfuse, so Langfuse can still infer it from its own model table.


@dataclass(frozen=True)
class Price:
    input: float
    output: float
    cache_read: float | None = None  # None -> same as input
    cache_write: float | None = None  # None -> same as input
    long: tuple[int, float, float] | None = None


# ANTHROPIC PRICES
# Source: Claude Code `claude-api` skill, model table "cached: 2026-11-03", and its
# shared/models.md + shared/prompt-caching.md (cache read multipliers; 5-minute
# cache writes are 1.25x input). Live page: https://platform.claude.com/docs/en/about-claude/pricing
# Recorded 2026-12-11.
ANTHROPIC_PRICES: dict[str, Price] = {
    "claude-fable-5-2": Price(8.00, 40.00, cache_read=0.20, cache_write=10.00),
    "claude-opus-5-5": Price(4.00, 20.00, cache_read=0.20, cache_write=5.00),
    "claude-opus-5": Price(5.00, 25.00, cache_read=0.50, cache_write=6.25),
    "claude-sonnet-5-5": Price(2.00, 10.00, cache_read=0.10, cache_write=2.50),
    "claude-sonnet-5": Price(2.00, 10.00, cache_read=0.20, cache_write=2.50),
    "claude-haiku-5-5": Price(
        0.10, 0.50, cache_read=0.01, cache_write=0.125, long=(100_000, 0.50, 2.50)
    ),
    "claude-haiku-4-5": Price(1.00, 5.00, cache_read=0.10, cache_write=1.25),
}

# OPENAI PRICES  -- UNVERIFIED AGAINST THE LIVE PAGE, CHECK BEFORE TRUSTING SPEND
# Source: https://developers.openai.com/api/docs/pricing (standard tier, short
# context) and https://developers.openai.com/api/docs/models, as returned by web
# search snippets on 2026-12-11. The pages themselves could not be fetched from
# the build sandbox, and search snippets disagreed on some cached-input figures.
# Only models whose id and prices appeared on the official domains are listed;
# every other OpenAI model costs 0.0 here (Langfuse may still infer its cost).
OPENAI_PRICES: dict[str, Price] = {
    "gpt-6.2-astra": Price(8.00, 40.00, cache_read=0.40, long=(272_000, 16.00, 60.00)),
    "gpt-6.1-sol": Price(2.00, 10.00, cache_read=0.10),
    "gpt-6-luna": Price(0.10, 0.50, cache_read=0.01),
}

PRICES: dict[str, dict[str, Price]] = {"anthropic": ANTHROPIC_PRICES, "openai": OPENAI_PRICES}


def find_price(provider: str, model: str) -> Price | None:
    """Exact id, else the longest known id that `model` starts with (dated snapshots)."""
    table = PRICES.get(provider, {})
    if model in table:
        return table[model]
    best = ""
    for known in table:
        if model.startswith(known + "-") and len(known) > len(best):
            best = known
    return table[best] if best else None


def cost_breakdown(
    provider: str,
    model: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> dict[str, float] | None:
    """USD per usage type, plus "total". None when the model has no known price.

    `input_tokens` is the uncached part only.
    """
    price = find_price(provider, model)
    if price is None:
        return None
    in_rate, out_rate = price.input, price.output
    prompt_tokens = input_tokens + cache_read_tokens + cache_write_tokens
    scale = 1.0
    if price.long and prompt_tokens > price.long[0]:
        scale = price.long[1] / price.input
        in_rate, out_rate = price.long[1], price.long[2]
    read_rate = (price.cache_read if price.cache_read is not None else price.input) * scale
    write_rate = (price.cache_write if price.cache_write is not None else price.input) * scale
    parts = {
        "input": input_tokens * in_rate / 1e6,
        "output": output_tokens * out_rate / 1e6,
        "cache_read": cache_read_tokens * read_rate / 1e6,
        "cache_write": cache_write_tokens * write_rate / 1e6,
    }
    parts["total"] = sum(parts.values())
    return parts


# --------------------------------------------------------------------------- helpers

TEXT_TYPES = ("text",)


def as_blocks(content: Any) -> list[dict]:
    """Message content as a list of neutral blocks (a plain string is one text block)."""
    if content is None:
        return []
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content else []
    return [b for b in content if isinstance(b, dict)]


def strict_schema(schema: dict) -> tuple[dict, bool]:
    """Prepare a JSON schema for native structured output.

    Returns a copy where every object that does not say otherwise has
    `additionalProperties: false` (both providers require it), and a flag telling
    whether every object also lists all of its properties as required (OpenAI's
    extra condition for strict mode).
    """
    out = copy.deepcopy(schema)
    all_required = True

    def walk(node: Any) -> None:
        nonlocal all_required
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if not isinstance(node, dict):
            return
        props = node.get("properties")
        if node.get("type") == "object" or isinstance(props, dict):
            node.setdefault("additionalProperties", False)
            if node["additionalProperties"] is not False:
                all_required = False
            if isinstance(props, dict) and set(props) - set(node.get("required") or []):
                all_required = False
        for value in node.values():
            walk(value)

    walk(out)
    return out, all_required


def schema_name(name: str) -> str:
    """A name OpenAI accepts for a schema: [a-zA-Z0-9_-], at most 64 characters."""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", name)[:64]
    return cleaned or "output"


def stripped(messages: list[dict]) -> list[dict]:
    """The same messages without `provider_state` (neutral content only)."""
    return [{k: v for k, v in m.items() if k != "provider_state"} for m in messages]
