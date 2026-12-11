"""Anthropic adapter: neutral messages <-> Messages API (`anthropic` SDK, AsyncAnthropic)."""
from __future__ import annotations

from typing import Any

import anthropic

from app.runtime.llm_common import (
    LLMError,
    ProviderResponse,
    as_blocks,
    strict_schema,
    stripped,
)

PROVIDER = "anthropic"
ENV_VAR = "ANTHROPIC_API_KEY"

# Above this the SDK refuses a non-streaming request (it could outlive the HTTP
# timeout), so larger outputs are streamed and collected.
STREAM_ABOVE_MAX_TOKENS = 16_000

_STOP = {
    "end_turn": "end",
    "stop_sequence": "end",
    "pause_turn": "end",
    "refusal": "end",
    "tool_use": "tool_use",
    "max_tokens": "max_tokens",
    "model_context_window_exceeded": "max_tokens",
}


def make_client(api_key: str, *, timeout: float, max_retries: int) -> anthropic.AsyncAnthropic:
    return anthropic.AsyncAnthropic(api_key=api_key, timeout=timeout, max_retries=max_retries)


# --------------------------------------------------------------- neutral -> Anthropic


def _block_to_anthropic(block: dict) -> dict | None:
    kind = block.get("type")
    if kind == "text":
        return {"type": "text", "text": block.get("text", "")} if block.get("text") else None
    if kind in ("image", "document"):
        return {
            "type": kind,
            "source": {
                "type": "base64",
                "media_type": block["media_type"],
                "data": block["data"],
            },
        }
    if kind == "tool_use":
        return {
            "type": "tool_use",
            "id": block["id"],
            "name": block["name"],
            "input": block.get("input") or {},
        }
    if kind == "tool_result":
        out: dict[str, Any] = {
            "type": "tool_result",
            "tool_use_id": block["tool_use_id"],
            "content": _result_content(block.get("content", "")),
        }
        if block.get("is_error"):
            out["is_error"] = True
        return out
    raise LLMError(f"Unknown content block type {kind!r} in messages", provider=PROVIDER)


def _result_content(content: Any) -> Any:
    if isinstance(content, str):
        return content
    return [b for b in (_block_to_anthropic(c) for c in as_blocks(content)) if b]


def to_anthropic_messages(messages: list[dict]) -> list[dict]:
    out: list[dict] = []
    for msg in messages:
        role = msg["role"]
        state = msg.get("provider_state")
        if role == "assistant" and state and state.get("provider") == PROVIDER:
            # Our own earlier answer: replay it verbatim, thinking blocks included.
            out.append({"role": "assistant", "content": state["content"]})
            continue
        blocks = as_blocks(msg.get("content"))
        if role == "user":
            # Anthropic wants tool results first in the user turn that answers tool calls.
            blocks = [b for b in blocks if b.get("type") == "tool_result"] + [
                b for b in blocks if b.get("type") != "tool_result"
            ]
        content = [b for b in (_block_to_anthropic(b) for b in blocks) if b]
        if content:
            out.append({"role": role, "content": content})
    return out


def to_anthropic_tools(tools: list[dict] | None) -> list[dict]:
    return [
        {
            "name": t["name"],
            "description": t.get("description", ""),
            "input_schema": t.get("input_schema") or {"type": "object", "properties": {}},
        }
        for t in tools or []
    ]


def build_request(
    *,
    model: str,
    system: str,
    messages: list[dict],
    tools: list[dict] | None,
    effort: str | None,
    max_tokens: int,
    json_schema: dict | None,
) -> dict:
    """Keyword arguments for `client.messages.create`.

    `thinking` is left out on purpose: current models run adaptive thinking by
    default and reject budgets; depth is steered with `output_config.effort`.
    """
    req: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "messages": to_anthropic_messages(messages),
    }
    if system:
        req["system"] = system
    if tools:
        req["tools"] = to_anthropic_tools(tools)
    output_config: dict[str, Any] = {}
    if effort:
        output_config["effort"] = effort
    if json_schema is not None:
        schema, _ = strict_schema(json_schema)
        output_config["format"] = {"type": "json_schema", "schema": schema}
    if output_config:
        req["output_config"] = output_config
    return req


# --------------------------------------------------------------- Anthropic -> neutral


def _dump(block: Any) -> dict:
    if isinstance(block, dict):
        return block
    return block.to_dict(mode="json")


def from_anthropic_response(resp: Any) -> ProviderResponse:
    content: list[dict] = []
    tool_calls: list[dict] = []
    texts: list[str] = []
    raw: list[dict] = []
    for block in resp.content or []:
        raw.append(_dump(block))
        kind = getattr(block, "type", None)
        if kind == "text":
            texts.append(block.text)
            content.append({"type": "text", "text": block.text})
        elif kind == "tool_use":
            call = {"id": block.id, "name": block.name, "input": dict(block.input or {})}
            tool_calls.append(call)
            content.append({"type": "tool_use", **call})
        # thinking and other provider-only blocks stay in provider_state only

    usage = resp.usage
    detail = resp.stop_reason or ""
    stop = _STOP.get(detail, "end")
    if tool_calls and stop == "end" and detail != "refusal":
        stop = "tool_use"
    return ProviderResponse(
        text="".join(texts),
        content=content,
        tool_calls=tool_calls,
        stop_reason=stop,
        stop_detail=detail,
        model=resp.model,
        input_tokens=getattr(usage, "input_tokens", 0) or 0,
        output_tokens=getattr(usage, "output_tokens", 0) or 0,
        cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
        cache_write_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
        provider_state={"provider": PROVIDER, "model": resp.model, "content": raw},
    )


# --------------------------------------------------------------------------- request


async def _send(client: Any, req: dict) -> Any:
    if req["max_tokens"] > STREAM_ABOVE_MAX_TOKENS:
        async with client.messages.stream(**req) as stream:
            return await stream.get_final_message()
    return await client.messages.create(**req)


def _to_error(exc: Exception) -> LLMError:
    if isinstance(exc, anthropic.APIStatusError):
        status = exc.status_code
        return LLMError(
            f"Anthropic API error {status}: {exc.message}",
            provider=PROVIDER,
            status_code=status,
            retryable=status in (408, 409, 429) or status >= 500,
        )
    if isinstance(exc, anthropic.APIConnectionError):  # includes timeouts
        return LLMError(f"Anthropic connection error: {exc}", provider=PROVIDER, retryable=True)
    return LLMError(f"Anthropic call failed: {exc}", provider=PROVIDER)


async def complete(
    client: Any,
    *,
    model: str,
    system: str,
    messages: list[dict],
    tools: list[dict] | None,
    effort: str | None,
    max_tokens: int,
    json_schema: dict | None,
) -> ProviderResponse:
    """One Messages API call. Rate limits and transient errors are retried by the SDK.

    Two request-shape problems are repaired once each instead of failing the call:
    a model that does not take `effort`, and replayed thinking blocks the API no
    longer accepts (history was edited): the documented recovery is to resend
    without them.
    """
    kwargs: dict[str, Any] = {
        "model": model, "system": system, "tools": tools, "effort": effort,
        "max_tokens": max_tokens, "json_schema": json_schema,
    }  # fmt: skip
    notes: list[str] = []
    for _ in range(3):
        req = build_request(messages=messages, **kwargs)
        try:
            resp = await _send(client, req)
        except anthropic.BadRequestError as exc:
            text = str(exc).lower()
            if kwargs["effort"] and "effort" in text:
                kwargs["effort"] = None
                notes.append("effort dropped: not supported by this model")
                continue
            if "thinking" in text and any(m.get("provider_state") for m in messages):
                messages = stripped(messages)
                notes.append("thinking blocks dropped: rejected on replay")
                continue
            raise _to_error(exc) from exc
        except anthropic.APIError as exc:
            raise _to_error(exc) from exc
        out = from_anthropic_response(resp)
        out.notes = notes
        return out
    raise LLMError("Anthropic request could not be repaired", provider=PROVIDER)
