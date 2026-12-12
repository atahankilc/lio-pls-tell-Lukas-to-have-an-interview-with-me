"""LLM layer: translation, normalisation, cost, guards and tracing. No network.

Provider clients are fakes that record the request and return real SDK response
objects, so the adapters are exercised against the SDKs' own types. The two live
smoke tests at the bottom run only when that provider's key is configured.
"""
import json
import uuid
from types import SimpleNamespace

import anthropic
import httpx2
import openai
import pytest
from anthropic.types import Message as AnthropicMessage
from openai.types.responses import Response as OpenAIResponse

from app.core.config import settings
from app.runtime import llm, llm_anthropic, llm_openai, tracing
from app.runtime.llm_common import cost_breakdown, find_price, strict_schema

PNG = "iVBORw0KGgo="
PDF = "JVBERi0xLjQ="
TOOLS = [
    {
        "name": "lookup",
        "description": "Look something up.",
        "input_schema": {"type": "object", "properties": {"q": {"type": "string"}}},
    }
]
SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}, "items": {"type": "array", "items": {"type": "object", "properties": {"n": {"type": "integer"}}, "required": ["n"]}}},
    "required": ["answer", "items"],
}


# --------------------------------------------------------------------------- fakes


def anthropic_message(content, stop_reason="end_turn", model="claude-opus-5-5", usage=None):
    return AnthropicMessage.model_validate(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": model,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "content": content,
            "usage": usage or {"input_tokens": 10, "output_tokens": 5},
        }
    )


def openai_response(output, status="completed", incomplete=None, model="gpt-test", usage=None):
    return OpenAIResponse.model_validate(
        {
            "id": "resp_1",
            "object": "response",
            "created_at": 1,
            "model": model,
            "status": status,
            "incomplete_details": {"reason": incomplete} if incomplete else None,
            "output": output,
            "parallel_tool_calls": True,
            "tool_choice": "auto",
            "tools": [],
            "usage": usage
            or {
                "input_tokens": 10,
                "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
                "output_tokens": 5,
                "output_tokens_details": {"reasoning_tokens": 0},
                "total_tokens": 15,
            },
        }
    )


def oa_text(text):
    return {
        "type": "message",
        "id": "msg_1",
        "role": "assistant",
        "status": "completed",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }


def oa_call(call_id="call_1", name="lookup", arguments='{"q": "x"}'):
    return {
        "type": "function_call",
        "id": "fc_1",
        "call_id": call_id,
        "name": name,
        "arguments": arguments,
        "status": "completed",
    }


class FakeEndpoint:
    """Stands in for `client.messages` / `client.responses`."""

    def __init__(self, *results):
        self.results = list(results)
        self.requests = []

    async def create(self, **kwargs):
        self.requests.append(kwargs)
        result = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(result, Exception):
            raise result
        return result


def fake_anthropic(*results):
    endpoint = FakeEndpoint(*results)
    return SimpleNamespace(messages=endpoint), endpoint


def fake_openai(*results):
    endpoint = FakeEndpoint(*results)
    return SimpleNamespace(responses=endpoint), endpoint


def bad_request(module, message):
    request = httpx2.Request("POST", "https://example.invalid/v1")
    response = httpx2.Response(400, request=request, json={"error": {"message": message}})
    return module.BadRequestError(message, response=response, body={"error": {"message": message}})


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    """Fresh counters, no real clients, tracing off unless a test turns it on."""
    llm.reset_counters()
    monkeypatch.setattr(llm, "_clients", {})
    monkeypatch.setattr(settings, "max_llm_calls", 0)
    tracing.set_client(None)
    yield
    tracing.reset_client()
    llm.reset_counters()


# ----------------------------------------------------------------- model resolution


def test_tiers_resolve_through_settings(monkeypatch):
    monkeypatch.setattr(settings, "tier_senior", "anthropic:claude-opus-5-5")
    monkeypatch.setattr(settings, "tier_mid", "openai:some-model")
    monkeypatch.setattr(settings, "tier_junior", "anthropic:claude-haiku-5-5")
    assert llm.resolve_model("senior") == ("anthropic", "claude-opus-5-5")
    assert llm.resolve_model("mid") == ("openai", "some-model")
    assert llm.resolve_model("junior") == ("anthropic", "claude-haiku-5-5")


def test_explicit_model_and_bad_specs():
    assert llm.resolve_model("openai:ft:base:org::id") == ("openai", "ft:base:org::id")
    for bad in ("claude-opus-5-5", "google:gemini", "anthropic:", "boss"):
        with pytest.raises(llm.LLMError):
            llm.resolve_model(bad)


async def test_missing_key_names_the_env_var(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "")
    monkeypatch.setattr(settings, "openai_api_key", "")
    with pytest.raises(llm.LLMError, match="ANTHROPIC_API_KEY"):
        await llm.call(model="anthropic:claude-opus-5-5", system="", messages=[])
    with pytest.raises(llm.LLMError, match="OPENAI_API_KEY"):
        await llm.call(model="openai:any", system="", messages=[])
    assert llm.call_count() == 0


def test_clients_are_created_lazily_and_reused(monkeypatch):
    monkeypatch.setattr(settings, "anthropic_api_key", "sk-test")
    monkeypatch.setattr(settings, "openai_api_key", "sk-test")
    a, o = llm._client("anthropic"), llm._client("openai")
    assert isinstance(a, anthropic.AsyncAnthropic) and isinstance(o, openai.AsyncOpenAI)
    assert llm._client("anthropic") is a and llm._client("openai") is o
    assert a.max_retries == llm.MAX_RETRIES and o.max_retries == llm.MAX_RETRIES


# ------------------------------------------------------------- neutral -> Anthropic

CONVERSATION = [
    {
        "role": "user",
        "content": [
            {"type": "text", "text": "Read these."},
            {"type": "image", "media_type": "image/png", "data": PNG},
            {"type": "document", "media_type": "application/pdf", "data": PDF, "filename": "c.pdf"},
        ],
    },
    {
        "role": "assistant",
        "content": [
            {"type": "text", "text": "Looking it up."},
            {"type": "tool_use", "id": "t1", "name": "lookup", "input": {"q": "x"}},
        ],
    },
    {
        "role": "user",
        "content": [
            {"type": "text", "text": "And then answer."},
            {"type": "tool_result", "tool_use_id": "t1", "content": "not found", "is_error": True},
        ],
    },
]


def test_anthropic_request_translation():
    req = llm_anthropic.build_request(
        model="claude-opus-5-5", system="Be brief.", messages=CONVERSATION, tools=TOOLS,
        effort="low", max_tokens=1000, json_schema=SCHEMA,
    )  # fmt: skip
    assert req["model"] == "claude-opus-5-5" and req["max_tokens"] == 1000
    assert req["system"] == "Be brief."
    assert "thinking" not in req and "temperature" not in req
    user, assistant, results = req["messages"]
    assert user["content"] == [
        {"type": "text", "text": "Read these."},
        {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG}},
        {"type": "document", "source": {"type": "base64", "media_type": "application/pdf", "data": PDF}},
    ]
    assert assistant["content"][1] == {"type": "tool_use", "id": "t1", "name": "lookup", "input": {"q": "x"}}
    # tool results lead the user turn
    assert results["content"][0] == {"type": "tool_result", "tool_use_id": "t1", "content": "not found", "is_error": True}
    assert results["content"][1] == {"type": "text", "text": "And then answer."}
    assert req["tools"] == TOOLS
    assert req["output_config"]["effort"] == "low"
    fmt = req["output_config"]["format"]
    assert fmt["type"] == "json_schema"
    assert fmt["schema"]["additionalProperties"] is False
    assert fmt["schema"]["properties"]["items"]["items"]["additionalProperties"] is False
    assert "additionalProperties" not in SCHEMA  # caller's schema is not mutated


def test_anthropic_plain_string_content_and_no_extras():
    req = llm_anthropic.build_request(
        model="m", system="", messages=[{"role": "user", "content": "hi"}], tools=None,
        effort=None, max_tokens=10, json_schema=None,
    )  # fmt: skip
    assert req["messages"] == [{"role": "user", "content": [{"type": "text", "text": "hi"}]}]
    assert "system" not in req and "tools" not in req and "output_config" not in req


def test_anthropic_response_translation():
    resp = anthropic_message(
        [
            {"type": "thinking", "thinking": "", "signature": "sig"},
            {"type": "text", "text": "Let me check."},
            {"type": "tool_use", "id": "toolu_1", "name": "lookup", "input": {"q": "x"}},
        ],
        stop_reason="tool_use",
        usage={"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 3, "cache_creation_input_tokens": 2},
    )
    out = llm_anthropic.from_anthropic_response(resp)
    assert out.text == "Let me check."
    assert out.tool_calls == [{"id": "toolu_1", "name": "lookup", "input": {"q": "x"}}]
    assert out.content == [
        {"type": "text", "text": "Let me check."},
        {"type": "tool_use", "id": "toolu_1", "name": "lookup", "input": {"q": "x"}},
    ]
    assert out.stop_reason == "tool_use"
    assert (out.input_tokens, out.output_tokens, out.cache_read_tokens, out.cache_write_tokens) == (10, 5, 3, 2)
    # thinking survives only in the replay state, and that state is plain JSON
    assert out.provider_state["content"][0] == {"type": "thinking", "thinking": "", "signature": "sig"}
    json.dumps(out.provider_state)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("end_turn", "end"),
        ("stop_sequence", "end"),
        ("pause_turn", "end"),
        ("refusal", "end"),
        ("tool_use", "tool_use"),
        ("max_tokens", "max_tokens"),
        ("model_context_window_exceeded", "max_tokens"),
    ],
)
def test_anthropic_stop_reasons(raw, expected):
    out = llm_anthropic.from_anthropic_response(anthropic_message([{"type": "text", "text": "x"}], raw))
    assert (out.stop_reason, out.stop_detail) == (expected, raw)


# ---------------------------------------------------------------- neutral -> OpenAI


def test_openai_request_translation():
    req = llm_openai.build_request(
        model="gpt-test", system="Be brief.", messages=CONVERSATION, tools=TOOLS,
        effort="high", max_tokens=1000, json_schema=SCHEMA, name="extract terms!",
    )  # fmt: skip
    assert req["model"] == "gpt-test" and req["max_output_tokens"] == 1000
    assert req["instructions"] == "Be brief."
    assert req["store"] is False and req["include"] == ["reasoning.encrypted_content"]
    assert req["reasoning"] == {"effort": "high"}
    user, text, call, result, follow_up = req["input"]
    assert user == {
        "role": "user",
        "content": [
            {"type": "input_text", "text": "Read these."},
            {"type": "input_image", "image_url": f"data:image/png;base64,{PNG}", "detail": "auto"},
            {"type": "input_file", "filename": "c.pdf", "file_data": f"data:application/pdf;base64,{PDF}"},
        ],
    }
    assert text == {"role": "assistant", "content": "Looking it up."}
    assert call == {"type": "function_call", "call_id": "t1", "name": "lookup", "arguments": '{"q": "x"}'}
    assert result == {"type": "function_call_output", "call_id": "t1", "output": "Error: not found"}
    assert follow_up == {"role": "user", "content": [{"type": "input_text", "text": "And then answer."}]}
    assert req["tools"] == [
        {"type": "function", "name": "lookup", "description": "Look something up.", "parameters": TOOLS[0]["input_schema"], "strict": False}
    ]
    fmt = req["text"]["format"]
    assert fmt["type"] == "json_schema" and fmt["name"] == "extract_terms_" and fmt["strict"] is True
    assert fmt["schema"]["additionalProperties"] is False


def test_openai_schema_with_optional_fields_is_not_strict():
    loose = {"type": "object", "properties": {"a": {"type": "string"}, "b": {"type": "string"}}, "required": ["a"]}
    req = llm_openai.build_request(
        model="m", system="", messages=[{"role": "user", "content": "hi"}], tools=None,
        effort=None, max_tokens=10, json_schema=loose,
    )  # fmt: skip
    assert req["text"]["format"]["strict"] is False and req["text"]["format"]["schema"] == loose
    assert req["input"] == [{"role": "user", "content": [{"type": "input_text", "text": "hi"}]}]
    assert "reasoning" not in req and "instructions" not in req and "tools" not in req


def test_openai_response_translation():
    resp = openai_response(
        [
            {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "enc"},
            oa_text("Let me check."),
            oa_call(),
        ],
        usage={
            "input_tokens": 100,
            "input_tokens_details": {"cached_tokens": 40, "cache_write_tokens": 10},
            "output_tokens": 7,
            "output_tokens_details": {"reasoning_tokens": 2},
            "total_tokens": 107,
        },
    )
    out = llm_openai.from_openai_response(resp)
    assert out.text == "Let me check."
    assert out.tool_calls == [{"id": "call_1", "name": "lookup", "input": {"q": "x"}}]
    assert out.content == [
        {"type": "text", "text": "Let me check."},
        {"type": "tool_use", "id": "call_1", "name": "lookup", "input": {"q": "x"}},
    ]
    assert out.stop_reason == "tool_use"
    assert (out.input_tokens, out.cache_read_tokens, out.cache_write_tokens, out.output_tokens) == (50, 40, 10, 7)
    assert [i["type"] for i in out.provider_state["items"]] == ["reasoning", "message", "function_call"]
    json.dumps(out.provider_state)


def test_openai_stop_reasons_and_bad_arguments():
    done = llm_openai.from_openai_response(openai_response([oa_text("x")]))
    assert (done.stop_reason, done.stop_detail) == ("end", "completed")
    cut = llm_openai.from_openai_response(openai_response([oa_text("x")], "incomplete", "max_output_tokens"))
    assert (cut.stop_reason, cut.stop_detail) == ("max_tokens", "incomplete:max_output_tokens")
    filtered = llm_openai.from_openai_response(openai_response([oa_text("x")], "incomplete", "content_filter"))
    assert filtered.stop_reason == "end"
    broken = llm_openai.from_openai_response(openai_response([oa_call(arguments='{"q": ')]))
    assert broken.stop_reason == "tool_use" and broken.tool_calls[0]["input"] == {"_raw_arguments": '{"q": '}


# ------------------------------------------------------------- round trip, switching


async def test_assistant_message_goes_back_to_either_provider(monkeypatch):
    a_client, a_endpoint = fake_anthropic(
        anthropic_message(
            [
                {"type": "thinking", "thinking": "", "signature": "sig"},
                {"type": "tool_use", "id": "toolu_1", "name": "lookup", "input": {"q": "x"}},
            ],
            "tool_use",
        )
    )
    o_client, o_endpoint = fake_openai(
        openai_response([{"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "enc"}, oa_call("call_9")])
    )
    monkeypatch.setattr(llm, "_clients", {"anthropic": a_client, "openai": o_client})

    messages = [{"role": "user", "content": "find x"}]
    first = await llm.call(model="anthropic:claude-opus-5-5", system="s", messages=messages, tools=TOOLS)
    assert first.stop_reason == "tool_use" and first.model == "anthropic:claude-opus-5-5"
    assert first.raw_assistant_message["role"] == "assistant"
    assert first.raw_assistant_message["content"] == [{"type": "tool_use", "id": "toolu_1", "name": "lookup", "input": {"q": "x"}}]
    messages += [
        first.raw_assistant_message,
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_1", "content": "42"}]},
    ]

    # same provider: the turn is replayed verbatim, thinking block included
    await llm.call(model="anthropic:claude-opus-5-5", system="s", messages=messages, tools=TOOLS)
    replayed = a_endpoint.requests[-1]["messages"][1]["content"]
    assert [b["type"] for b in replayed] == ["thinking", "tool_use"]

    # other provider: only the neutral blocks cross over
    second = await llm.call(model="openai:gpt-test", system="s", messages=messages, tools=TOOLS)
    sent = o_endpoint.requests[-1]["input"]
    assert sent[1] == {"type": "function_call", "call_id": "toolu_1", "name": "lookup", "arguments": '{"q": "x"}'}
    assert sent[2] == {"type": "function_call_output", "call_id": "toolu_1", "output": "42"}
    assert not any(i.get("type") == "thinking" for i in sent)
    messages += [
        second.raw_assistant_message,
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "call_9", "content": "ok"}]},
    ]

    # OpenAI again: its reasoning item is replayed; Anthropic's turn stays neutral
    await llm.call(model="openai:gpt-test", system="s", messages=messages, tools=TOOLS)
    assert [i.get("type", "message") for i in o_endpoint.requests[-1]["input"]] == [
        "message", "function_call", "function_call_output", "reasoning", "function_call", "function_call_output",
    ]  # fmt: skip

    # and back to Anthropic: the OpenAI turn arrives as a plain tool_use block
    await llm.call(model="anthropic:claude-opus-5-5", system="s", messages=messages, tools=TOOLS)
    back = a_endpoint.requests[-1]["messages"]
    assert back[3]["content"] == [{"type": "tool_use", "id": "call_9", "name": "lookup", "input": {"q": "x"}}]
    assert back[4]["content"][0]["tool_use_id"] == "call_9"
    json.dumps(messages)  # the whole history can be persisted


async def test_json_schema_result_is_the_json_text(monkeypatch):
    client, endpoint = fake_anthropic(anthropic_message([{"type": "text", "text": '{"answer": "a", "items": []}'}]))
    monkeypatch.setattr(llm, "_clients", {"anthropic": client})
    result = await llm.call(model="anthropic:claude-haiku-5-5", system="", messages=[{"role": "user", "content": "x"}], json_schema=SCHEMA)
    assert json.loads(result.text) == {"answer": "a", "items": []}
    assert endpoint.requests[0]["output_config"]["format"]["type"] == "json_schema"


# -------------------------------------------------------------------------- repairs


async def test_anthropic_effort_is_dropped_when_the_model_rejects_it():
    client, endpoint = fake_anthropic(
        bad_request(anthropic, "output_config.effort: not supported on this model"),
        anthropic_message([{"type": "text", "text": "ok"}]),
    )
    out = await llm_anthropic.complete(
        client, model="m", system="", messages=[{"role": "user", "content": "x"}], tools=None,
        effort="high", max_tokens=10, json_schema=None,
    )  # fmt: skip
    assert out.text == "ok" and out.notes
    assert "output_config" not in endpoint.requests[1]


async def test_anthropic_rejected_thinking_blocks_are_stripped_once():
    history = [
        {"role": "user", "content": "x"},
        {
            "role": "assistant",
            "content": [{"type": "text", "text": "a"}],
            "provider_state": {"provider": "anthropic", "content": [{"type": "thinking", "thinking": "", "signature": "s"}, {"type": "text", "text": "a"}]},
        },
        {"role": "user", "content": "y"},
    ]
    client, endpoint = fake_anthropic(
        bad_request(anthropic, "messages.1.content.0: Invalid `signature` in `thinking` block."),
        anthropic_message([{"type": "text", "text": "ok"}]),
    )
    out = await llm_anthropic.complete(
        client, model="m", system="", messages=history, tools=None, effort=None, max_tokens=10, json_schema=None
    )
    assert out.text == "ok"
    assert endpoint.requests[1]["messages"][1]["content"] == [{"type": "text", "text": "a"}]
    assert "provider_state" in history[1]  # caller's history is untouched


async def test_openai_reasoning_parts_are_dropped_when_rejected():
    client, endpoint = fake_openai(
        bad_request(openai, "Encrypted content is not supported with this model."),
        bad_request(openai, "Unsupported parameter: 'reasoning.effort'"),
        openai_response([oa_text("ok")]),
    )
    out = await llm_openai.complete(
        client, model="m", system="", messages=[{"role": "user", "content": "x"}], tools=None,
        effort="low", max_tokens=10, json_schema=None,
    )  # fmt: skip
    assert out.text == "ok" and len(out.notes) == 2
    assert "include" not in endpoint.requests[2] and "reasoning" not in endpoint.requests[2]


async def test_provider_errors_become_llm_errors(monkeypatch):
    client, _ = fake_anthropic(bad_request(anthropic, "messages: something is wrong"))
    monkeypatch.setattr(llm, "_clients", {"anthropic": client})
    with pytest.raises(llm.LLMError) as err:
        await llm.call(model="anthropic:claude-opus-5-5", system="", messages=[{"role": "user", "content": "x"}])
    assert err.value.provider == "anthropic" and err.value.status_code == 400 and not err.value.retryable

    request = httpx2.Request("POST", "https://example.invalid/v1")
    client, _ = fake_openai(openai.APIConnectionError(request=request))
    monkeypatch.setattr(llm, "_clients", {"openai": client})
    with pytest.raises(llm.LLMError) as err:
        await llm.call(model="openai:m", system="", messages=[{"role": "user", "content": "x"}])
    assert err.value.provider == "openai" and err.value.retryable

    with pytest.raises(llm.LLMError, match="effort"):
        await llm.call(model="openai:m", system="", messages=[], effort="extreme")


# ----------------------------------------------------------------------------- cost


def test_cost_calculation():
    cost = cost_breakdown("anthropic", "claude-opus-5-5", input_tokens=1_000_000, output_tokens=100_000, cache_read_tokens=500_000, cache_write_tokens=200_000)
    assert cost["input"] == pytest.approx(4.00)
    assert cost["output"] == pytest.approx(2.00)
    assert cost["cache_read"] == pytest.approx(0.10)
    assert cost["cache_write"] == pytest.approx(1.00)
    assert cost["total"] == pytest.approx(7.10)


def test_cost_long_prompt_tier_snapshots_and_unknown_models():
    short = cost_breakdown("anthropic", "claude-haiku-5-5", input_tokens=100_000, output_tokens=1_000_000)
    long = cost_breakdown("anthropic", "claude-haiku-5-5", input_tokens=100_001, output_tokens=1_000_000)
    assert short["total"] == pytest.approx(0.01 + 0.50)
    assert long["total"] == pytest.approx(100_001 * 0.50 / 1e6 + 2.50)
    assert find_price("anthropic", "claude-opus-5-5-20991231") is find_price("anthropic", "claude-opus-5-5")
    assert find_price("anthropic", "claude-opus-5") is not find_price("anthropic", "claude-opus-5-5")
    assert cost_breakdown("openai", "model-nobody-priced", input_tokens=10, output_tokens=10) is None


async def test_call_reports_tokens_cost_and_spend(monkeypatch):
    usage = {"input_tokens": 1000, "output_tokens": 500, "cache_read_input_tokens": 2000, "cache_creation_input_tokens": 0}
    a_client, _ = fake_anthropic(anthropic_message([{"type": "text", "text": "hi"}], usage=usage, model="claude-sonnet-5-5"))
    o_client, _ = fake_openai(openai_response([oa_text("hi")], model="model-nobody-priced"))
    monkeypatch.setattr(llm, "_clients", {"anthropic": a_client, "openai": o_client})
    monkeypatch.setattr(settings, "tier_mid", "anthropic:claude-sonnet-5-5")

    result = await llm.call(model="mid", system="", messages=[{"role": "user", "content": "x"}])
    expected = (1000 * 2.00 + 500 * 10.00 + 2000 * 0.10) / 1e6
    assert result.cost_usd == pytest.approx(expected)
    assert (result.input_tokens, result.output_tokens, result.cache_read_tokens) == (3000, 500, 2000)
    assert result.text == "hi" and result.stop_reason == "end" and result.tool_calls == []
    assert result.trace_id is None  # tracing is off in this test

    unpriced = await llm.call(model="openai:model-nobody-priced", system="", messages=[{"role": "user", "content": "x"}])
    assert unpriced.cost_usd == 0.0
    await llm.call(model="mid", system="", messages=[{"role": "user", "content": "x"}])
    assert llm.spend() == {"anthropic": pytest.approx(2 * expected), "openai": 0.0}
    assert llm.call_count() == 3


def test_strict_schema_reports_optional_properties():
    _, all_required = strict_schema(SCHEMA)
    assert all_required
    _, all_required = strict_schema({"type": "object", "properties": {"a": {}}, "additionalProperties": True, "required": ["a"]})
    assert not all_required


# ----------------------------------------------------------------------- call guard


async def test_max_llm_calls_guard(monkeypatch):
    client, endpoint = fake_anthropic(anthropic_message([{"type": "text", "text": "hi"}]))
    monkeypatch.setattr(llm, "_clients", {"anthropic": client})
    monkeypatch.setattr(settings, "max_llm_calls", 2)
    kwargs = {"model": "anthropic:claude-haiku-5-5", "system": "", "messages": [{"role": "user", "content": "x"}]}
    await llm.call(**kwargs)
    await llm.call(**kwargs)
    with pytest.raises(llm.LLMCallLimitError, match="MAX_LLM_CALLS"):
        await llm.call(**kwargs)
    assert len(endpoint.requests) == 2 and llm.call_count() == 2
    assert issubclass(llm.LLMCallLimitError, llm.LLMError)

    monkeypatch.setattr(settings, "max_llm_calls", 0)  # 0 = no limit
    await llm.call(**kwargs)
    assert llm.call_count() == 3


# -------------------------------------------------------------------------- tracing


async def test_tracing_is_a_noop_without_keys(monkeypatch):
    monkeypatch.setattr(settings, "langfuse_public_key", "")
    monkeypatch.setattr(settings, "langfuse_secret_key", "")
    tracing.reset_client()
    assert tracing.client() is None and not tracing.enabled()
    agent = SimpleNamespace(id="a1", role="analyst", tier="mid", version=3, scope={"customer": "c1"}, model=None)
    with tracing.agent_turn_trace(agent, "message", case_id=7) as turn:
        with tracing.tool_span("lookup", {"q": "x"}) as span:
            span.update(output="y")
        turn.update(output="done")
        assert turn.trace_id is None and turn.trace_url is None and not turn.active
    tracing.score("abc", "quality", 1.0, comment="fine")
    tracing.score(None, "quality", "good")
    tracing.flush()
    with pytest.raises(ValueError), tracing.tool_span("boom", {}):
        raise ValueError("tool failed")


def test_score_passes_metadata_through(monkeypatch):
    """Version-aware scores (D-033): the evaluator version reaches Langfuse as score metadata."""
    sent = []
    fake = SimpleNamespace(create_score=lambda **kw: sent.append(kw))
    monkeypatch.setattr(tracing, "client", lambda: fake)
    tracing.score("t1", "mail_check", 1.0, "ok", metadata={"evaluator_version": "checker-v5"})
    tracing.score("t2", "quality", 0.0)
    assert sent[0]["metadata"] == {"evaluator_version": "checker-v5"} and sent[0]["trace_id"] == "t1"
    assert sent[1]["metadata"] is None


@pytest.fixture
def langfuse_spans():
    """A real Langfuse client that exports to memory instead of the network."""
    from langfuse import Langfuse
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
        InMemorySpanExporter,
    )

    exporter = InMemorySpanExporter()
    client = Langfuse(
        public_key=f"pk-lf-unit-test-{uuid.uuid4().hex}",  # the SDK keeps one client per key
        secret_key="sk-lf-unit-test",
        base_url="http://127.0.0.1:9",
        span_exporter=exporter,
        tracer_provider=TracerProvider(),
    )
    tracing.set_client(client)

    def spans():
        client.flush()
        return {s.name: s for s in exporter.get_finished_spans()}

    yield spans
    tracing.set_client(None)


def _attr(span, suffix):
    """The one attribute whose key ends with `suffix` (JSON-decoded when possible)."""
    matches = [v for k, v in span.attributes.items() if k.endswith(suffix)]
    assert len(matches) == 1, (suffix, dict(span.attributes))
    try:
        return json.loads(matches[0]) if isinstance(matches[0], str) else matches[0]
    except json.JSONDecodeError:
        return matches[0]


async def test_generation_nests_in_the_agent_turn_trace(monkeypatch, langfuse_spans):
    usage = {"input_tokens": 1000, "output_tokens": 500, "cache_read_input_tokens": 2000, "cache_creation_input_tokens": 0}
    client, _ = fake_anthropic(anthropic_message([{"type": "text", "text": "hi"}], usage=usage, model="claude-sonnet-5-5"))
    monkeypatch.setattr(llm, "_clients", {"anthropic": client})
    agent = SimpleNamespace(id="analyst-1", role="contract_analyst", tier="mid", version=3, scope={"customer": "c1"}, model=None)

    with tracing.agent_turn_trace(agent, "message", case_id=7, thread_id="t-1") as turn:
        result = await llm.call(
            model="anthropic:claude-sonnet-5-5", system="s", messages=[{"role": "user", "content": "x"}],
            name="think", agent_id="analyst-1", metadata={"step": 1},
        )  # fmt: skip
        with tracing.tool_span("lookup", {"q": "x"}) as span:
            span.set_output("y", ok=True)
        with tracing.tool_span("failing", {}) as span:
            span.set_output("no such file", ok=False)
        assert turn.trace_id and result.trace_id == turn.trace_id

    spans = langfuse_spans()
    root, gen, tool = spans["agent-turn"], spans["think"], spans["lookup"]
    assert root.parent is None
    assert gen.parent.span_id == root.context.span_id and tool.parent.span_id == root.context.span_id
    assert format(root.context.trace_id, "032x") == turn.trace_id

    # trace attributes reach the root and its children
    for span in (root, gen, tool):
        assert _attr(span, "user.id") == "analyst-1"
        assert _attr(span, "session.id") == "case-7"
        assert set(_attr(span, "trace.tags")) == {"agent:analyst-1", "role:contract_analyst", "tier:mid", "v3", "customer:c1"}
        assert _attr(span, "trace.name") == "agent-turn"
        assert _attr(span, "trace.metadata.trigger") == "message"
        assert _attr(span, "trace.metadata.agent_version") == 3
    assert _attr(root, "trace.metadata.model") == settings.tier_mid

    assert _attr(gen, "observation.type") == "generation" and _attr(tool, "observation.type") == "tool"
    assert _attr(gen, "observation.model.name") == "claude-sonnet-5-5"
    assert _attr(gen, "observation.usage_details") == {"input": 1000, "output": 500, "cache_read_input_tokens": 2000}
    cost = _attr(gen, "observation.cost_details")
    assert cost["total"] == pytest.approx(result.cost_usd) and result.cost_usd > 0
    assert _attr(gen, "observation.metadata.agent_id") == "analyst-1"
    assert _attr(gen, "observation.metadata.step") == 1
    assert _attr(gen, "observation.output") == "hi"
    assert _attr(tool, "observation.input") == {"q": "x"} and _attr(tool, "observation.output") == "y"
    assert _attr(spans["failing"], "observation.level") == "ERROR"


async def test_call_outside_a_turn_is_its_own_trace(monkeypatch, langfuse_spans):
    client, _ = fake_openai(openai_response([oa_text("hi")], model="model-nobody-priced"))
    monkeypatch.setattr(llm, "_clients", {"openai": client})
    result = await llm.call(
        model="openai:model-nobody-priced", system="s", name="judge-tone", agent_id="judge",
        messages=[{"role": "user", "content": "x"}],
    )  # fmt: skip
    gen = langfuse_spans()["judge-tone"]
    assert gen.parent is None and format(gen.context.trace_id, "032x") == result.trace_id
    assert _attr(gen, "trace.name") == "judge-tone"
    assert _attr(gen, "trace.metadata.agent_id") == "judge"
    assert not [k for k in gen.attributes if k.endswith("cost_details")]  # unknown price: Langfuse decides
    assert tracing.current_trace_id() is None  # nothing left open


async def test_failed_call_marks_the_generation(monkeypatch, langfuse_spans):
    client, _ = fake_anthropic(bad_request(anthropic, "messages: something is wrong"))
    monkeypatch.setattr(llm, "_clients", {"anthropic": client})
    with pytest.raises(llm.LLMError):
        await llm.call(model="anthropic:claude-opus-5-5", system="", messages=[{"role": "user", "content": "x"}], name="broken")
    gen = langfuse_spans()["broken"]
    assert _attr(gen, "observation.level") == "ERROR"


def test_render_messages_hides_replay_state_and_fingerprints_media(monkeypatch):
    rendered = tracing.render_messages(
        "sys",
        [
            {"role": "user", "content": [{"type": "document", "media_type": "application/pdf", "data": PDF}]},
            {"role": "assistant", "content": [{"type": "text", "text": "a"}], "provider_state": {"provider": "openai", "items": []}},
        ],
    )
    assert rendered[0] == {"role": "system", "content": "sys"}
    assert rendered[1]["content"][0]["data"] == f"data:application/pdf;base64,{PDF}"
    assert len(rendered[1]["content"][0]["sha256"]) == 16
    assert "provider_state" not in rendered[2]
    monkeypatch.setattr(tracing, "MAX_MEDIA_BASE64_CHARS", 4)
    big = tracing.render_messages("", [{"role": "user", "content": [{"type": "image", "media_type": "image/png", "data": PNG}]}])
    assert PNG not in big[0]["content"][0]["data"]


# ------------------------------------------------------------------------------ live

LIVE_SCHEMA = {
    "type": "object",
    "properties": {"city": {"type": "string"}, "country": {"type": "string"}},
    "required": ["city", "country"],
}


async def _live_smoke(model):
    """Tool call, tool result, then structured output: the whole path once."""
    tracing.reset_client()  # trace for real when Langfuse keys exist
    messages = [{"role": "user", "content": "Use the lookup tool with q='capital of France', then tell me the answer."}]
    first = await llm.call(model=model, system="Use tools when asked.", messages=messages, tools=TOOLS, name="live-smoke", effort="low", max_tokens=2000)
    assert first.stop_reason == "tool_use" and first.tool_calls[0]["name"] == "lookup"
    assert first.input_tokens > 0 and first.output_tokens > 0
    messages += [
        first.raw_assistant_message,
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": first.tool_calls[0]["id"], "content": "Paris, France"}]},
    ]
    second = await llm.call(model=model, system="Use tools when asked.", messages=messages, tools=TOOLS, name="live-smoke", effort="low", max_tokens=2000, json_schema=LIVE_SCHEMA)
    assert second.stop_reason == "end"
    assert json.loads(second.text)["city"].lower() == "paris"
    tracing.flush()


@pytest.mark.skipif(not settings.anthropic_api_key, reason="ANTHROPIC_API_KEY not set")
async def test_live_anthropic():
    await _live_smoke("anthropic:claude-haiku-5-5")


@pytest.mark.skipif(not settings.openai_api_key, reason="OPENAI_API_KEY not set")
async def test_live_openai():
    tiers = [t for t in (settings.tier_junior, settings.tier_mid, settings.tier_senior) if t.startswith("openai:")]
    if not tiers:
        pytest.skip("no tier points at an OpenAI model; set one in .env to run this")
    await _live_smoke(tiers[0])
