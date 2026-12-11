"""The access layer against the real Langfuse SDK (v5) with a recorded-shape HTTP transport:
the requests it sends and the response fields it reads. No network."""
import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from langfuse import Langfuse

from app.management import langfuse_client as lf

NOW = datetime.now(UTC).replace(microsecond=0)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def observation(id, type, name, **extra):
    base = {"id": id, "traceId": "tr1", "startTime": iso(NOW), "endTime": iso(NOW + timedelta(seconds=9)),
            "projectId": "p", "parentObservationId": None if name == "agent-turn" else "root", "type": type,
            "name": name, "level": "DEFAULT", "statusMessage": None, "version": "v3", "environment": "default",
            "bookmarked": False, "public": False, "userId": "analyst-1", "sessionId": "case-7",
            "isRootObservation": name == "agent-turn", "latency": None, "tags": ["agent:analyst-1", "tier:mid", "v3"],
            "traceName": "agent-turn", "release": None, "modelId": None, "inputPrice": None, "outputPrice": None,
            "totalPrice": None,
            "metadata": {"agent_id": "analyst-1", "agent_version": 3, "role": "analyst", "tier": "mid", "trigger": "duty"}}
    return base | extra


PAGES = {
    None: {"data": [observation("root", "AGENT", "agent-turn", latency=9.0, input="go", output="done"),
                    observation("g1", "GENERATION", "agent-step", model="some-model", totalCost=0.12,
                                usageDetails={"input": 900, "output": 120, "total": 1020},
                                costDetails={"input": 0.1, "output": 0.02, "total": 0.12})],
           "meta": {"cursor": "next"}},
    "next": {"data": [observation("t1", "TOOL", "open_case", level="ERROR", input='{"title": "x"}', output="no evidence")],
             "meta": {"cursor": None}},
}


@pytest.fixture
def sdk(use_langfuse):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        path, q = request.url.path, dict(request.url.params)
        if path.endswith("/v2/observations"):
            return httpx.Response(200, json=PAGES[q.get("cursor")])
        if path.endswith("/v3/scores"):
            return httpx.Response(200, json={"data": [
                {"id": "s1", "projectId": "p", "name": "evidence_cited", "value": 1, "dataType": "NUMERIC", "source": "API",
                 "timestamp": iso(NOW), "environment": "default", "createdAt": iso(NOW), "updatedAt": iso(NOW),
                 "comment": "ok", "subject": {"kind": "trace", "id": "tr1"}},
                {"id": "s2", "projectId": "p", "name": "approved", "value": True, "dataType": "BOOLEAN", "source": "EVAL",
                 "timestamp": iso(NOW), "environment": "default", "createdAt": iso(NOW), "updatedAt": iso(NOW),
                 "subject": {"kind": "observation", "id": "g1", "traceId": "tr1"}}], "meta": {"cursor": None, "limit": 100}})
        if path.endswith("/v2/metrics"):
            return httpx.Response(200, json={"data": [{"providedModelName": "some-model", "sum_totalCost": 1.5}]})
        return httpx.Response(200, json={})

    # The SDK keeps one set of resources per public key, so each test gets its own.
    client = Langfuse(public_key=f"pk-lf-test-{id(requests)}", secret_key="sk-lf-test", base_url="http://langfuse.invalid",
                      tracing_enabled=False, httpx_client=httpx.Client(transport=httpx.MockTransport(handler)))
    use_langfuse(client)
    return requests


def test_turns_from_observations_api_v2(sdk):
    data = lf.window("analyst-1", NOW - timedelta(hours=1))
    assert lf.status()["last_error"] == ""
    (turn,) = data["turns"]
    assert (turn["agent_id"], turn["version"], turn["tier"], turn["role"], turn["trigger"]) == ("analyst-1", 3, "mid", "analyst", "duty")
    assert (turn["cost_usd"], turn["input_tokens"], turn["output_tokens"]) == (0.12, 900, 120)
    assert (turn["llm_calls"], turn["tool_calls"], turn["tool_errors"], turn["latency_s"]) == (1, 1, 1, 9.0)
    first, second = [r for r in sdk if r.url.path.endswith("/v2/observations")]
    q = dict(first.url.params)
    assert q["userId"] == "analyst-1" and "fromStartTime" in q and "usage" in q["fields"] and "metadata" in q["fields"]
    assert dict(second.url.params)["cursor"] == "next"

    detail = lf.trace_detail("tr1")
    assert detail["tool_calls"] == [{"name": "open_case", "input": {"title": "x"}, "ok": False, "result": "no evidence"}]
    assert "io" in dict(sdk[-1].url.params)["fields"] and dict(sdk[-1].url.params)["traceId"] == "tr1"


def test_scores_api_v3_and_metrics_v2(sdk):
    scores = lf.scores(since=NOW - timedelta(hours=1), names=["evidence_cited", "approved"])
    assert [(s["name"], s["value"], s["trace_id"]) for s in scores] == [("evidence_cited", 1, "tr1"), ("approved", 1.0, "tr1")]
    q = dict(next(r for r in sdk if r.url.path.endswith("/v3/scores")).url.params)
    assert q["fields"] == "details,subject" and q["name"] == "evidence_cited,approved" and "fromTimestamp" in q

    assert lf.cost_by_model(NOW - timedelta(days=1)) == {"some-model": 1.5}
    mq = json.loads(dict(next(r for r in sdk if r.url.path.endswith("/v2/metrics")).url.params)["query"])
    assert mq["metrics"] == [{"measure": "totalCost", "aggregation": "sum"}] and mq["config"] == {"row_limit": 1000}
    assert lf.status()["last_error"] == ""
