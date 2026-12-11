"""OpenAI adapter: neutral messages <-> Responses API (`openai` SDK, AsyncOpenAI).

Responses, not Chat Completions: OpenAI recommends it for all new projects, and
its current reasoning models only do function calling there
(https://developers.openai.com/api/docs/guides/migrate-to-responses, read 2026-12-11).
Calls are stateless (`store=False`); reasoning items come back encrypted and are
replayed from `provider_state`, as the reasoning guide recommends.
"""
from __future__ import annotations

import json
from typing import Any

import openai

from app.runtime.llm_common import (
    LLMError,
    ProviderResponse,
    as_blocks,
    schema_name,
    strict_schema,
    stripped,
)

PROVIDER = "openai"
ENV_VAR = "OPENAI_API_KEY"
ENCRYPTED_REASONING = "reasoning.encrypted_content"


def make_client(api_key: str, *, timeout: float, max_retries: int) -> openai.AsyncOpenAI:
    return openai.AsyncOpenAI(api_key=api_key, timeout=timeout, max_retries=max_retries)


# ----------------------------------------------------------------- neutral -> OpenAI


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in as_blocks(content) if b.get("type") == "text")


def _user_part(block: dict) -> dict | None:
    kind = block.get("type")
    if kind == "text":
        return {"type": "input_text", "text": block["text"]} if block.get("text") else None
    if kind == "image":
        return {
            "type": "input_image",
            "image_url": f"data:{block['media_type']};base64,{block['data']}",
            "detail": "auto",
        }
    if kind == "document":
        return {
            "type": "input_file",
            "filename": block.get("filename") or "document.pdf",
            "file_data": f"data:{block['media_type']};base64,{block['data']}",
        }
    raise LLMError(f"Unknown content block type {kind!r} in a user message", provider=PROVIDER)


def to_openai_input(messages: list[dict]) -> list[dict]:
    """Neutral messages as Responses API input items."""
    items: list[dict] = []
    for msg in messages:
        role = msg["role"]
        state = msg.get("provider_state")
        if role == "assistant" and state and state.get("provider") == PROVIDER:
            # Our own earlier answer: replay the output items verbatim (reasoning included).
            # A reasoning item without its encrypted payload cannot be resolved by a
            # stateless call, so it is left out.
            items.extend(
                i for i in state["items"]
                if i.get("type") != "reasoning" or i.get("encrypted_content")
            )  # fmt: skip
            continue
        blocks = as_blocks(msg.get("content"))
        if role == "assistant":
            for block in blocks:
                kind = block.get("type")
                if kind == "text" and block.get("text"):
                    items.append({"role": "assistant", "content": block["text"]})
                elif kind == "tool_use":
                    items.append(
                        {
                            "type": "function_call",
                            "call_id": block["id"],
                            "name": block["name"],
                            "arguments": json.dumps(block.get("input") or {}),
                        }
                    )
            continue
        # user turn: tool results are items of their own and must come first
        parts: list[dict] = []
        for block in blocks:
            if block.get("type") == "tool_result":
                output = _text_of(block.get("content", ""))
                if block.get("is_error") and not output.lower().startswith("error"):
                    output = f"Error: {output}"
                items.append(
                    {
                        "type": "function_call_output",
                        "call_id": block["tool_use_id"],
                        "output": output,
                    }
                )
        for block in blocks:
            if block.get("type") != "tool_result":
                part = _user_part(block)
                if part:
                    parts.append(part)
        if parts:
            items.append({"role": "user", "content": parts})
    return items


def to_openai_tools(tools: list[dict] | None) -> list[dict]:
    return [
        {
            "type": "function",
            "name": t["name"],
            "description": t.get("description", ""),
            "parameters": t.get("input_schema") or {"type": "object", "properties": {}},
            "strict": False,  # tool schemas come from pydantic and are not strict-shaped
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
    name: str = "output",
    encrypted_reasoning: bool = True,
) -> dict:
    """Keyword arguments for `client.responses.create`."""
    req: dict[str, Any] = {
        "model": model,
        "input": to_openai_input(messages),
        "max_output_tokens": max_tokens,
        "store": False,
    }
    if encrypted_reasoning:
        req["include"] = [ENCRYPTED_REASONING]
    if system:
        req["instructions"] = system
    if tools:
        req["tools"] = to_openai_tools(tools)
    if effort:
        req["reasoning"] = {"effort": effort}
    if json_schema is not None:
        schema, all_required = strict_schema(json_schema)
        req["text"] = {
            "format": {
                "type": "json_schema",
                "name": schema_name(name),
                "schema": schema if all_required else json_schema,
                "strict": all_required,
            }
        }
    return req


# ----------------------------------------------------------------- OpenAI -> neutral


def _dump(item: Any) -> dict:
    if isinstance(item, dict):
        return item
    return item.to_dict(mode="json")


def _parse_arguments(raw: str | None) -> dict:
    try:
        value = json.loads(raw or "{}")
    except json.JSONDecodeError:
        return {"_raw_arguments": raw}
    return value if isinstance(value, dict) else {"value": value}


def from_openai_response(resp: Any) -> ProviderResponse:
    content: list[dict] = []
    tool_calls: list[dict] = []
    texts: list[str] = []
    raw: list[dict] = []
    for item in resp.output or []:
        raw.append(_dump(item))
        kind = getattr(item, "type", None)
        if kind == "message":
            for part in item.content or []:
                ptype = getattr(part, "type", None)
                text = part.text if ptype == "output_text" else getattr(part, "refusal", "")
                if text:
                    texts.append(text)
                    content.append({"type": "text", "text": text})
        elif kind == "function_call":
            call = {
                "id": item.call_id,
                "name": item.name,
                "input": _parse_arguments(item.arguments),
            }
            tool_calls.append(call)
            content.append({"type": "tool_use", **call})
        # reasoning items stay in provider_state only

    status = getattr(resp, "status", None) or "completed"
    reason = getattr(getattr(resp, "incomplete_details", None), "reason", None)
    detail = f"{status}:{reason}" if reason else status
    if status == "incomplete" and reason == "max_output_tokens":
        stop = "max_tokens"
    elif tool_calls:
        stop = "tool_use"
    else:
        stop = "end"

    usage = getattr(resp, "usage", None)
    total_in = getattr(usage, "input_tokens", 0) or 0
    details = getattr(usage, "input_tokens_details", None)
    cached = getattr(details, "cached_tokens", 0) or 0
    written = getattr(details, "cache_write_tokens", 0) or 0
    return ProviderResponse(
        text="".join(texts),
        content=content,
        tool_calls=tool_calls,
        stop_reason=stop,
        stop_detail=detail,
        model=resp.model,
        # OpenAI reports cache reads and writes as parts of input_tokens.
        input_tokens=max(total_in - cached - written, 0),
        output_tokens=getattr(usage, "output_tokens", 0) or 0,
        cache_read_tokens=cached,
        cache_write_tokens=written,
        provider_state={"provider": PROVIDER, "model": resp.model, "items": raw},
    )


# --------------------------------------------------------------------------- request


def _to_error(exc: Exception) -> LLMError:
    if isinstance(exc, openai.APIStatusError):
        status = exc.status_code
        return LLMError(
            f"OpenAI API error {status}: {exc.message}",
            provider=PROVIDER,
            status_code=status,
            retryable=status in (408, 409, 429) or status >= 500,
        )
    if isinstance(exc, openai.APIConnectionError):  # includes timeouts
        return LLMError(f"OpenAI connection error: {exc}", provider=PROVIDER, retryable=True)
    return LLMError(f"OpenAI call failed: {exc}", provider=PROVIDER)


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
    name: str = "output",
) -> ProviderResponse:
    """One Responses API call. Rate limits and transient errors are retried by the SDK.

    A model that takes no reasoning effort, or no encrypted reasoning, gets the
    request once more without that part instead of failing the call.
    """
    encrypted = True
    notes: list[str] = []
    for _ in range(3):
        req = build_request(
            model=model, system=system, messages=messages, tools=tools, effort=effort,
            max_tokens=max_tokens, json_schema=json_schema, name=name,
            encrypted_reasoning=encrypted,
        )  # fmt: skip
        try:
            resp = await client.responses.create(**req)
        except openai.BadRequestError as exc:
            text = str(exc).lower()
            if encrypted and ("encrypted" in text or "include" in text):
                encrypted = False
                messages = stripped(messages)
                notes.append("encrypted reasoning dropped: not supported by this model")
                continue
            if effort and ("reasoning" in text or "effort" in text):
                effort = None
                notes.append("effort dropped: not supported by this model")
                continue
            raise _to_error(exc) from exc
        except openai.APIError as exc:
            raise _to_error(exc) from exc
        out = from_openai_response(resp)
        out.notes = notes
        return out
    raise LLMError("OpenAI request could not be repaired", provider=PROVIDER)
