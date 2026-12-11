"""Thin read and write access to Langfuse for the management loop.

Built on the Python SDK v5 `api` namespace: Observations API v2 (`api.observations`),
Scores API v3 (`api.scores.get_many`), Metrics API v2 (`api.metrics`), datasets and
experiments. There is no trace list endpoint any more: a "trace" here is the set of
observation rows that share a `trace_id`, grouped in `window()`.

What we rely on (set by `app.runtime.tracing`, see docs/architecture.md):
- root observation of a turn: name `agent-turn`, type AGENT
- `user_id` = agent id (propagated to every observation of the trace)
- metadata `agent_version`, `role`, `tier`, `model`, `trigger`, `case_id`; version `v<n>`
- tags `agent:<id>`, `role:<role>`, `tier:<tier>`, `v<n>`, `customer:<id>`
- generations carry `total_cost` and `usage_details`; tool calls are TOOL observations
  whose level is ERROR when the tool failed

Everything is synchronous (call it through `asyncio.to_thread` from async code) and
degrades gracefully: with no keys, or when Langfuse fails, reads return empty results
and writes return False. `status()` says which of the two it was.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from app.runtime import tracing

log = logging.getLogger("management.langfuse")

TURN_TRACE_NAME = "agent-turn"
EXPERIMENT_ENVIRONMENT = "sdk-experiment"  # set by the SDK's experiment runner
SYNTHETIC_TAG = "synthetic"
SYNTHETIC_PREFIX = "synthetic-"  # agent ids of synthetic traces start with this
OBS_FIELDS = "core,basic,usage,metrics,metadata,model,trace_context"
OBS_PAGE = 1000
SCORE_PAGE = 100

_last_error = ""


def client() -> Any | None:
    return tracing.client()


def enabled() -> bool:
    return client() is not None


def status() -> dict:
    return {"enabled": enabled(), "last_error": _last_error}


def _fail(what: str, exc: Exception) -> None:
    global _last_error
    _last_error = f"{what}: {type(exc).__name__}: {exc}"[:500]
    log.warning("Langfuse %s failed: %s", what, exc)


def _utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _jsonish(value: Any) -> Any:
    """Observations API v2 returns input and output as raw strings; parse when they are JSON."""
    if isinstance(value, str) and value[:1] in ("{", "[", '"'):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


# --------------------------------------------------------------------------- observations


def _obs_dict(o: Any) -> dict:
    g = lambda k, d=None: getattr(o, k, d)
    cost = g("total_cost")
    if cost is None:
        cost = (g("cost_details") or {}).get("total")
    return {
        "id": g("id"), "trace_id": g("trace_id"), "parent_id": g("parent_observation_id"),
        "type": str(g("type") or "").upper(), "name": g("name"), "level": str(g("level") or "").upper(),
        "status_message": g("status_message"), "version": g("version"), "environment": g("environment"),
        "user_id": g("user_id"), "session_id": g("session_id"), "is_root": bool(g("is_root_observation")),
        "start_time": _utc(g("start_time")), "end_time": _utc(g("end_time")), "latency": g("latency"),
        "model": g("model"), "usage": dict(g("usage_details") or {}), "cost": float(cost or 0.0),
        "metadata": g("metadata") if isinstance(g("metadata"), dict) else {}, "tags": list(g("tags") or []),
        "trace_name": g("trace_name"), "input": g("input"), "output": g("output"),
    }


def observations(*, user_id: str | None = None, trace_id: str | None = None, name: str | None = None,
                 type: str | None = None, since: datetime | None = None, until: datetime | None = None,
                 tags: list[str] | None = None, with_io: bool = False, max_items: int = 5000) -> tuple[list[dict], bool]:
    """Observation rows, newest first. Returns (rows, truncated)."""
    lf = client()
    if lf is None:
        return [], False
    fields = OBS_FIELDS + (",io" if with_io else "")
    flt = json.dumps([{"type": "arrayOptions", "column": "tags", "operator": "any of", "value": tags}]) if tags else None
    rows: list[dict] = []
    cursor = None
    try:
        while True:
            page = lf.api.observations.get_many(
                fields=fields, limit=min(OBS_PAGE if not with_io else 100, max_items), cursor=cursor,
                user_id=user_id, trace_id=trace_id, name=name, type=type,
                from_start_time=_utc(since), to_start_time=_utc(until), filter=flt)
            rows.extend(_obs_dict(o) for o in (page.data or []))
            cursor = getattr(page.meta, "cursor", None)
            # A page may be short or empty while a cursor is still present; only the cursor ends it.
            if not cursor or len(rows) >= max_items:
                break
    except Exception as e:
        _fail("observations query", e)
        return rows, False
    return rows[:max_items], bool(cursor)


def _tokens(usage: dict) -> tuple[int, int]:
    out = int(usage.get("output", 0) or 0)
    inp = sum(int(v or 0) for k, v in usage.items() if k != "total" and not k.startswith("output"))
    return inp, out


def _version(root: dict) -> int | None:
    for cand in (root["metadata"].get("agent_version"), root.get("version"),
                 *(t for t in root["tags"] if re.fullmatch(r"v\d+", str(t)))):
        m = re.fullmatch(r"v?(\d+)", str(cand or "").strip().strip('"'))
        if m:
            return int(m.group(1))
    return None


def _md(root: dict, key: str) -> str | None:
    v = root["metadata"].get(key)
    return None if v is None else str(v).strip('"')


def group_turns(rows: list[dict]) -> tuple[list[dict], dict[str, float]]:
    """Group observation rows into agent turns. Returns (turns, cost of everything else by trace name)."""
    by_trace: dict[str, list[dict]] = {}
    for r in rows:
        by_trace.setdefault(r["trace_id"], []).append(r)
    turns: list[dict] = []
    other: dict[str, float] = {}
    for trace_id, obs in by_trace.items():
        root = next((o for o in obs if o["name"] == TURN_TRACE_NAME and o["type"] in ("AGENT", "SPAN", "")), None)
        cost = sum(o["cost"] for o in obs if o["type"] == "GENERATION")
        if root is None and any(o["trace_name"] == TURN_TRACE_NAME for o in obs):
            # The turn started before the window: its root row is outside it. Trace attributes are
            # propagated to every observation, so any row identifies the turn; only latency is unknown.
            first = min(obs, key=lambda o: o["start_time"] or datetime.max.replace(tzinfo=UTC))
            root = first | {"latency": None, "start_time": first["start_time"], "end_time": None, "level": "DEFAULT",
                            "input": None, "output": None}
        if root is None:
            label = next((o["trace_name"] for o in obs if o["trace_name"]), None) or obs[0]["name"] or "unknown"
            other[label] = other.get(label, 0.0) + cost
            continue
        gens = [o for o in obs if o["type"] == "GENERATION"]
        tools = [o for o in obs if o["type"] == "TOOL"]
        tok = [_tokens(o["usage"]) for o in gens]
        latency = root["latency"]
        if latency is None and root["start_time"] and root["end_time"]:
            latency = (root["end_time"] - root["start_time"]).total_seconds()
        trigger = _md(root, "trigger")
        turns.append({
            "trace_id": trace_id, "agent_id": root["user_id"] or _md(root, "agent_id"),
            "version": _version(root), "tier": _md(root, "tier"), "role": _md(root, "role"),
            "model": _md(root, "model"), "trigger": trigger, "case_id": _md(root, "case_id"),
            "started_at": root["start_time"], "latency_s": float(latency) if latency is not None else None,
            "status": "error" if root["level"] == "ERROR" else "ok",
            "cost_usd": cost, "input_tokens": sum(t[0] for t in tok), "output_tokens": sum(t[1] for t in tok),
            "llm_calls": len(gens), "tool_calls": len(tools),
            "tool_errors": sum(1 for o in tools if o["level"] == "ERROR"),
            "experiment": trigger == "experiment" or str(root["environment"] or "").startswith(EXPERIMENT_ENVIRONMENT),
            "synthetic": SYNTHETIC_TAG in root["tags"] or str(root["user_id"] or "").startswith(SYNTHETIC_PREFIX),
            "input": root.get("input"), "output": root.get("output"),
        })
    turns.sort(key=lambda t: t["started_at"] or datetime.min.replace(tzinfo=UTC), reverse=True)
    return turns, other


def window(agent_id: str | None = None, since: datetime | None = None, until: datetime | None = None,
           max_items: int = 5000) -> dict:
    """Everything traced in a time window, as turns. `agent_id` filters on `user_id`.

    Returns {"turns": [...], "other_cost": {trace name: usd}, "truncated": bool, "enabled": bool}.
    """
    if not enabled():
        return {"turns": [], "other_cost": {}, "truncated": False, "enabled": False}
    rows, truncated = observations(user_id=agent_id, since=since or datetime.now(UTC) - timedelta(hours=24),
                                   until=until, max_items=max_items)
    turns, other = group_turns(rows)
    return {"turns": turns, "other_cost": other, "truncated": truncated, "enabled": True}


def trace_detail(trace_id: str) -> dict | None:
    """One turn with its content: input, closing output and every tool call with arguments."""
    rows, _ = observations(trace_id=trace_id, with_io=True, max_items=500)
    if not rows:
        return None
    turns, _ = group_turns(rows)
    turn = turns[0] if turns else {"trace_id": trace_id}
    tools = sorted((o for o in rows if o["type"] == "TOOL"), key=lambda o: o["start_time"] or datetime.min.replace(tzinfo=UTC))
    turn["tool_calls"] = [{"name": o["name"], "input": _jsonish(o["input"]), "ok": o["level"] != "ERROR",
                           "result": str(_jsonish(o["output"]) or "")[:2000]} for o in tools]
    turn["input"], turn["output"] = _jsonish(turn.get("input")), _jsonish(turn.get("output"))
    return turn


def trace_url(trace_id: str | None) -> str | None:
    lf = client()
    if lf is None or not trace_id:
        return None
    try:
        return lf.get_trace_url(trace_id=trace_id)
    except Exception:
        return None


def delete_traces(trace_ids: list[str]) -> bool:
    lf = client()
    if lf is None or not trace_ids:
        return False
    try:
        for i in range(0, len(trace_ids), 100):
            lf.api.trace.delete_multiple(trace_ids=trace_ids[i:i + 100])
        return True
    except Exception as e:
        _fail("trace delete", e)
        return False


# --------------------------------------------------------------------------- scores


def _score_dict(s: Any) -> dict:
    subject = getattr(s, "subject", None)
    kind = str(getattr(subject, "kind", "") or "").lower()
    trace_id = getattr(subject, "id", None) if kind == "trace" else getattr(subject, "trace_id", None)
    value = getattr(s, "value", None)
    if isinstance(value, bool):
        value = 1.0 if value else 0.0
    return {"id": getattr(s, "id", None), "name": getattr(s, "name", None), "value": value,
            "data_type": str(getattr(s, "data_type", "") or ""), "trace_id": trace_id, "subject_kind": kind,
            "comment": getattr(s, "comment", None), "timestamp": _utc(getattr(s, "timestamp", None)),
            "source": str(getattr(s, "source", "") or "")}


def scores(*, since: datetime | None = None, until: datetime | None = None, names: list[str] | None = None,
           trace_id: str | None = None, max_items: int = 3000) -> list[dict]:
    """Scores in a time window (or of one trace), with the trace each belongs to."""
    lf = client()
    if lf is None:
        return []
    out: list[dict] = []
    cursor = None
    try:
        while True:
            page = lf.api.scores.get_many(limit=SCORE_PAGE, cursor=cursor, fields="details,subject",
                                          name=",".join(names) if names else None, trace_id=trace_id,
                                          from_timestamp=_utc(since), to_timestamp=_utc(until))
            out.extend(_score_dict(s) for s in (page.data or []))
            cursor = getattr(page.meta, "cursor", None)
            if not cursor or len(out) >= max_items:
                break
    except Exception as e:
        _fail("scores query", e)
    return out[:max_items]


def create_score(trace_id: str | None, name: str, value: float | str, comment: str | None = None, *,
                 score_id: str | None = None, metadata: dict | None = None) -> bool:
    """Attach a score to a trace. A stable `score_id` makes re-scoring an update, not a duplicate."""
    lf = client()
    if lf is None or not trace_id:
        return False
    try:
        lf.create_score(trace_id=trace_id, name=name, value=value, comment=(comment or None), score_id=score_id,
                        data_type="NUMERIC" if isinstance(value, int | float) else "CATEGORICAL", metadata=metadata)
        return True
    except Exception as e:
        _fail("score create", e)
        return False


# --------------------------------------------------------------------------- metrics


def metrics(query: dict) -> list[dict]:
    """Metrics API v2. `query` as documented: view, metrics, dimensions, filters, from/toTimestamp."""
    lf = client()
    if lf is None:
        return []
    try:
        return list(lf.api.metrics.metrics(query=json.dumps(query)).data or [])
    except Exception as e:
        _fail("metrics query", e)
        return []


def cost_by_model(since: datetime, until: datetime | None = None) -> dict[str, float]:
    """Total cost per model name over every traced LLM call (agent turns, judges, extraction)."""
    iso = lambda d: _utc(d).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = metrics({
        "view": "observations", "metrics": [{"measure": "totalCost", "aggregation": "sum"}],
        "dimensions": [{"field": "providedModelName"}], "filters": [],
        "fromTimestamp": iso(since), "toTimestamp": iso(until or datetime.now(UTC) + timedelta(minutes=1)),
        "orderBy": [{"field": "sum_totalCost", "direction": "desc"}], "config": {"row_limit": 1000}})
    return {str(r.get("providedModelName") or "unknown"): float(r.get("sum_totalCost") or 0.0) for r in rows}


# --------------------------------------------------------------------------- datasets


def ensure_dataset(name: str, description: str = "", metadata: dict | None = None) -> bool:
    lf = client()
    if lf is None:
        return False
    try:
        lf.create_dataset(name=name, description=description or None, metadata=metadata)  # upserts by name
        return True
    except Exception as e:
        _fail("dataset create", e)
        return False


def add_dataset_item(dataset: str, *, input: Any, expected_output: Any = None, metadata: dict | None = None,
                     source_trace_id: str | None = None, item_id: str | None = None) -> bool:
    lf = client()
    if lf is None:
        return False
    try:
        lf.create_dataset_item(dataset_name=dataset, input=input, expected_output=expected_output, metadata=metadata,
                               source_trace_id=source_trace_id, id=item_id)
        return True
    except Exception as e:
        _fail("dataset item create", e)
        return False


def dataset_items(dataset: str, limit: int | None = None) -> list[Any]:
    """Active items of a Langfuse dataset, as the SDK's DatasetItem objects (usable in experiments)."""
    lf = client()
    if lf is None:
        return []
    try:
        items = [i for i in lf.get_dataset(dataset).items if str(getattr(i, "status", "ACTIVE")).upper().endswith("ACTIVE")]
    except Exception as e:
        _fail("dataset read", e)
        return []
    return items[:limit] if limit else items


def list_datasets() -> list[dict]:
    lf = client()
    if lf is None:
        return []
    try:
        page = lf.api.datasets.list(limit=100)
        return [{"name": d.name, "description": getattr(d, "description", None)} for d in (page.data or [])]
    except Exception as e:
        _fail("dataset list", e)
        return []


def flush() -> None:
    tracing.flush()
