"""A stand-in for the Langfuse SDK client, shaped like the parts the management layer calls."""
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from app.core.db import session
from app.core.models import Customer
from app.runtime import registry
from app.runtime.models import Turn
from app.runtime.registry import AgentSpec


def obs(trace_id, type, name, *, user_id="a1", level="DEFAULT", cost=None, usage=None, metadata=None, tags=None,
        start=None, latency=None, input=None, output=None, version=None, environment="default",
        trace_name="agent-turn"):
    start = start or datetime.now(UTC) - timedelta(minutes=5)
    return SimpleNamespace(
        id=f"{trace_id}-{name}-{id(object())}", trace_id=trace_id, parent_observation_id=None, type=type, name=name,
        level=level, status_message=None, version=version, environment=environment, user_id=user_id, session_id=None,
        is_root_observation=name == "agent-turn", start_time=start, end_time=start + timedelta(seconds=latency or 1),
        latency=latency, model="m", usage_details=usage or {}, cost_details=None, total_cost=cost,
        metadata=metadata or {}, tags=tags or [], trace_name=trace_name, input=input, output=output)


def turn_trace(trace_id, agent_id="a1", version=1, tier="mid", cost=0.1, tool_errors=0, trigger="duty", tools=None,
               role="analyst", latency=12.0, extra_tags=()):
    """Observation rows of one traced agent turn: root, two generations, tool calls."""
    md = {"agent_id": agent_id, "agent_version": version, "role": role, "tier": tier, "model": "p:m", "trigger": trigger}
    tags = [f"agent:{agent_id}", f"role:{role}", f"tier:{tier}", f"v{version}", *extra_tags]
    rows = [obs(trace_id, "AGENT", "agent-turn", user_id=agent_id, metadata=md, tags=tags, latency=latency,
                version=f"v{version}", input="do the thing", output="did the thing")]
    for _ in range(2):
        rows.append(obs(trace_id, "GENERATION", "agent-step", user_id=agent_id, cost=cost / 2,
                        usage={"input": 1000, "output": 100, "cache_read_input_tokens": 500}, metadata=md, tags=tags))
    calls = tools if tools is not None else [("sql", {"query": "select 1"}, True)] * 2
    for i, (name, inp, ok) in enumerate(calls):
        ok = ok and i >= tool_errors
        rows.append(obs(trace_id, "TOOL", name, user_id=agent_id, level="DEFAULT" if ok else "ERROR", metadata=md,
                        tags=tags, input=json.dumps(inp), output="ok" if ok else "boom"))
    return rows


class FakeLangfuse:
    def __init__(self, rows=None, scores=None, page_size=1000):
        self.rows = list(rows or [])
        self.score_rows = list(scores or [])
        self.created_scores: list[dict] = []
        self.datasets: dict[str, list[dict]] = {}
        self.deleted: list[str] = []
        self.metric_rows: list[dict] = []
        self.calls: list[tuple] = []
        self.page_size = page_size
        self.api = SimpleNamespace(
            observations=SimpleNamespace(get_many=self._observations),
            scores=SimpleNamespace(get_many=self._scores),
            metrics=SimpleNamespace(metrics=self._metrics),
            trace=SimpleNamespace(delete_multiple=lambda trace_ids: self.deleted.extend(trace_ids)),
            datasets=SimpleNamespace(list=lambda limit=None: SimpleNamespace(
                data=[SimpleNamespace(name=n, description="") for n in self.datasets])))

    def _observations(self, *, fields=None, limit=None, cursor=None, user_id=None, trace_id=None, name=None, type=None,
                      from_start_time=None, to_start_time=None, filter=None, **_):
        self.calls.append(("observations", user_id, trace_id, cursor))
        rows = [r for r in self.rows
                if (user_id is None or r.user_id == user_id) and (trace_id is None or r.trace_id == trace_id)
                and (from_start_time is None or r.start_time >= from_start_time)
                and (to_start_time is None or r.start_time < to_start_time)]
        if filter:
            wanted = set(json.loads(filter)[0]["value"])
            rows = [r for r in rows if wanted & set(r.tags)]
        start = int(cursor or 0)
        page = rows[start:start + self.page_size]
        nxt = str(start + self.page_size) if start + self.page_size < len(rows) else None
        return SimpleNamespace(data=page, meta=SimpleNamespace(cursor=nxt))

    def _scores(self, *, trace_id=None, name=None, **_):
        rows = self.score_rows + [SimpleNamespace(
            id=c.get("score_id"), name=c["name"], value=c["value"], data_type="NUMERIC", comment=c.get("comment"),
            timestamp=datetime.now(UTC), source="API", subject=SimpleNamespace(kind="trace", id=c["trace_id"]))
            for c in self.created_scores]
        rows = [r for r in rows if trace_id is None or r.subject.id == trace_id]
        return SimpleNamespace(data=rows, meta=SimpleNamespace(cursor=None))

    def _metrics(self, *, query):
        self.calls.append(("metrics", json.loads(query)))
        return SimpleNamespace(data=self.metric_rows)

    def create_score(self, **kw):
        self.created_scores = [c for c in self.created_scores if c.get("score_id") != kw.get("score_id") or not kw.get("score_id")]
        self.created_scores.append(kw)

    def create_dataset(self, *, name, **kw):
        self.datasets.setdefault(name, [])

    def create_dataset_item(self, *, dataset_name, id=None, **kw):
        items = self.datasets.setdefault(dataset_name, [])
        items[:] = [i for i in items if i["id"] != id]
        items.append({"id": id, **kw})

    def get_dataset(self, name):
        if name not in self.datasets:
            raise KeyError(name)
        return SimpleNamespace(items=[SimpleNamespace(status="ACTIVE", dataset_id="d1", **i) for i in self.datasets[name]])

    def get_trace_url(self, *, trace_id):
        return f"https://langfuse.test/trace/{trace_id}"

    def flush(self):
        pass


def score(trace_id, name, value):
    return SimpleNamespace(id=f"{trace_id}-{name}", name=name, value=value, data_type="NUMERIC", comment="",
                           timestamp=datetime.now(UTC), source="API", subject=SimpleNamespace(kind="trace", id=trace_id))


def hire(role="analyst", by="test", **kw):
    with session() as s:
        if not s.get(Customer, "testco"):
            s.add(Customer(id="testco", name="Test Co", workspace_path="/nowhere"))
    spec = AgentSpec(**({"name": "Tess", "title": "Analyst", "role": role, "system_prompt": "You analyse.",
                         "scope": {"customer": "testco"}} | kw))
    return registry.hire_agent(spec, by=by, reason="test hire")


def add_turn(agent_id, *, version=1, cost=0.1, tier="mid", status="ok", tool_calls=4, tool_errors=0, trace_id=None,
             minutes_ago=5, input_text="Look at the new orders.", summary="Looked. Nothing wrong.", dry_run=False):
    start = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    with session() as s:
        t = Turn(agent_id=agent_id, agent_version=version, trigger="duty", status=status, model="p:m", tier=tier,
                 input_text=input_text, summary=summary, llm_calls=3, tool_calls=tool_calls, tool_errors=tool_errors,
                 input_tokens=3000, output_tokens=300, cost_usd=cost, trace_id=trace_id, dry_run=dry_run,
                 started_at=start, finished_at=start + timedelta(seconds=20))
        s.add(t)
        s.flush()
        return t.id


async def fake_run_experiment(self, *, name, run_name, data, task, evaluators, **_):
    """Mimics the SDK runner: task per item, then item evaluators."""
    results = []
    for item in data:
        output = await task(item=item)
        evs = []
        for ev in evaluators:
            evs.extend(await ev(input=item.input, output=output, expected_output=item.expected_output, metadata=item.metadata))
        results.append(SimpleNamespace(item=item, output=output, evaluations=evs, trace_id="exp-trace"))
    self.calls.append(("experiment", run_name, len(data)))
    return SimpleNamespace(item_results=results, experiment_url=f"https://langfuse.test/experiments/{run_name}")


FakeLangfuse._run_experiment_async = fake_run_experiment
