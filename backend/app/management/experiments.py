"""Datasets from real work, and experiments that replay them against a candidate config.

A finished turn becomes a dataset item: what the agent was shown as new (the input to
replay), what the evaluators said about the original (the expected properties), and
where it came from. Turns that an evaluator failed are added as hard cases.

`run_experiment` replays items through `app.runtime.agent.run_turn(..., dry_run=True)`
once with the live config and once with the candidate, scores both with the same
evaluators and returns the comparison. The live agent, its memory and the outside world
are not touched. With Langfuse keys the two arms are Langfuse experiments on the
agent's dataset; without them the same loop runs locally on recent turns.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.core import events
from app.core.db import session
from app.core.models import Agent, now
from app.management import evaluators as evals
from app.management import langfuse_client as lf
from app.management import mconfig, performance
from app.management.models import ExperimentRecord

log = logging.getLogger("management.experiments")

CANDIDATE_FIELDS = ("system_prompt", "tier", "model", "effort", "tools", "scope")  # what run_turn can override
MAX_ITEMS = 25
MAX_CONCURRENCY = 2
SPLITS = ("all", "dev", "holdout")


def dataset_name(agent_id: str) -> str:
    return f"agent-turns/{agent_id}"


def _item(t: performance.TurnStat, kind: str, failed: list[str] | None, scores: dict[str, float] | None) -> dict:
    return {"input": {"input_text": t.input_text, "trigger": t.trigger},
            "expected_output": {"scores_in_production": scores or {}, "status": t.status},
            "metadata": {"agent_id": t.agent_id, "agent_version": t.version, "tier": t.tier, "kind": kind,
                         "failed_evaluators": failed or [], "production_cost_usd": round(t.cost_usd, 5),
                         "source_turn": t.key}}


def add_turn(t: performance.TurnStat, kind: str = "sample", failed: list[str] | None = None,
             scores: dict[str, float] | None = None) -> bool:
    """Add one finished turn to its agent's Langfuse dataset. The item id is stable, so adding
    the same turn again updates it (a sample can later become a hard case)."""
    if not t.input_text or not lf.enabled():
        return False
    name = dataset_name(t.agent_id)
    if not lf.ensure_dataset(name, f"Real turns of agent {t.agent_id}, replayed to test config changes.",
                             {"agent_id": t.agent_id}):
        return False
    item = _item(t, kind, failed, scores)
    return lf.add_dataset_item(name, input=item["input"], expected_output=item["expected_output"],
                               metadata=item["metadata"], source_trace_id=t.trace_id,
                               item_id=f"{t.agent_id}-{t.key}"[:100])


def _candidate_turns(agent_id: str, since_hours: float) -> tuple[list[performance.TurnStat], dict]:
    since = now() - timedelta(hours=since_hours)
    turns, _ = performance.collect_turns(agent_id, since)
    turns = [t for t in turns if t.input_text]
    return turns, performance.collect_scores(turns, since)


def build_dataset(agent_id: str, limit: int = 20, since_hours: float = 72) -> dict:
    """Fill the agent's dataset from its recent turns: every failure first, then recent samples."""
    turns, scores = _candidate_turns(agent_id, since_hours)
    hard = [t for t in turns if any(v < 0.5 for v in scores.get(t.key, {}).values()) or t.status != "ok"]
    rest = [t for t in turns if t not in hard]
    added = {"hard_case": 0, "sample": 0}
    for t in (hard + rest)[:limit]:
        kind = "hard_case" if t in hard else "sample"
        failed = [k for k, v in scores.get(t.key, {}).items() if v < 0.5]
        if add_turn(t, kind, failed, scores.get(t.key)):
            added[kind] += 1
    return {"dataset": dataset_name(agent_id), "added": added, "turns_available": len(turns),
            "stored_in_langfuse": lf.enabled()}


def _field(item: Any, key: str) -> Any:
    return item.get(key) if isinstance(item, dict) else getattr(item, key, None)


def item_id(item: Any) -> str:
    return str(_field(item, "id") or (_field(item, "metadata") or {}).get("source_turn") or "")


def split_of(item: Any) -> str:
    """Which half an item belongs to. Fixed by its id, so "dev" and "holdout" never overlap:
    tune a prompt on dev, then confirm it on holdout, which the tuning never saw."""
    return "dev" if int(hashlib.sha1(item_id(item).encode()).hexdigest(), 16) % 2 == 0 else "holdout"


BENCHMARK_PREFIX = "benchmark/"  # ground truth for developer benchmarks: never an agent's input


def load_items(agent_id: str, dataset: str | None, limit: int, split: str = "all") -> tuple[list[Any], str]:
    """Items to replay: the Langfuse dataset when there is one, else recent turns built on the spot."""
    name = dataset or dataset_name(agent_id)
    if name.startswith(BENCHMARK_PREFIX):
        raise ValueError("That dataset is reserved for the developers' benchmark and cannot be used in experiments.")
    items = lf.dataset_items(name)
    if items:
        # Hard cases first: they are the ones a cheaper config is most likely to break.
        items.sort(key=lambda i: (getattr(i, "metadata", None) or {}).get("kind") != "hard_case")
    else:
        turns, scores = _candidate_turns(agent_id, 72)
        items = [_item(t, "sample", None, scores.get(t.key)) for t in turns]
        name = f"{name} (not stored: recent turns)"
    if split != "all":
        items = [i for i in items if split_of(i) == split]
    return items[:limit], name


def _used_before(agent_id: str) -> set[str]:
    """Ids of items that earlier experiments on this agent have already replayed."""
    seen: set[str] = set()
    with session() as s:
        for r in s.scalars(select(ExperimentRecord).where(ExperimentRecord.agent_id == agent_id)):
            seen.update(i.get("id", "") for i in (r.result or {}).get("items_used", []))
    return seen


def _aggregate(results: list[dict]) -> dict:
    n = len(results)
    cost = sum(r["output"].get("cost_usd", 0.0) for r in results)
    ok = sum(1 for r in results if r["output"].get("status") == "ok")
    acc: dict[str, list[float]] = {}
    for r in results:
        for name, value in r["scores"].items():
            acc.setdefault(name, []).append(value)
    return {"items": n, "ok": ok, "cost_usd": round(cost, 4), "cost_per_turn_usd": round(cost / n, 4) if n else None,
            "input_tokens": sum(r["output"].get("input_tokens", 0) for r in results),
            "output_tokens": sum(r["output"].get("output_tokens", 0) for r in results),
            "tool_errors": sum(r["output"].get("tool_errors", 0) for r in results),
            "scores": {k: {"mean": round(sum(v) / len(v), 3), "n": len(v)} for k, v in sorted(acc.items())}}


async def _run_arm(agent: Agent, label: str, override: dict | None, items: list[Any], evaluators: list,
                   run_name: str) -> dict:
    from langfuse import Evaluation

    from app.runtime.agent import run_turn

    async def task(*, item, **_):
        inp = _field(item, "input") or {}
        text = inp.get("input_text") if isinstance(inp, dict) else str(inp)
        res = await run_turn(agent.id, "wake", config_override=override, dry_run=True, input_override=text or "")
        if res is None:
            raise RuntimeError(f"agent {agent.id} could not be run")
        return {"status": res.status, "summary": res.summary, "cost_usd": res.cost_usd,
                "input_tokens": res.input_tokens, "output_tokens": res.output_tokens,
                "tool_calls": res.tool_calls, "tool_errors": sum(1 for c in res.tool_calls if not c["ok"]),
                "input_text": text or ""}

    async def evaluate(*, input, output, expected_output=None, metadata=None, **_):
        rec = evals.TurnRecord(key="experiment", agent_id=agent.id, role=agent.role, version=agent.version,
                               status=output["status"], input_text=output.get("input_text", ""),
                               summary=output.get("summary", ""), tool_calls=output.get("tool_calls", []),
                               live_cases=False)
        out = []
        for e in evaluators:
            try:
                value, comment = await evals.apply(e, rec)
            except Exception as exc:
                log.warning("evaluator %s failed in experiment: %s", e.name, exc)
                continue
            if value is not None:
                out.append(Evaluation(name=e.name, value=float(value), comment=comment[:500]))
        return out

    client = lf.client()
    results: list[dict] = []
    url = None
    if client is not None and items and not isinstance(items[0], dict):
        meta = {"agent_id": agent.id, "arm": label, "base_version": str(agent.version),
                "override": ",".join(sorted(override or {})) or "none"}
        kwargs = {"name": f"{agent.id} config test", "run_name": run_name, "data": items, "task": task,
                  "evaluators": [evaluate], "max_concurrency": MAX_CONCURRENCY, "metadata": meta,
                  "description": f"{label} arm for agent {agent.id} (v{agent.version})"}
        runner = getattr(client, "_run_experiment_async", None)
        if runner is not None:
            # Same event loop as the app, so the provider clients of llm.call can be reused.
            try:
                result = await runner(**kwargs, composite_evaluator=None, run_evaluators=[])
            except TypeError:
                result = await asyncio.to_thread(client.run_experiment, **kwargs)
        else:
            result = await asyncio.to_thread(client.run_experiment, **kwargs)
        url = getattr(result, "experiment_url", None)
        for ir in result.item_results:
            if isinstance(ir.output, dict):
                results.append({"output": ir.output, "scores": {ev.name: float(ev.value) for ev in ir.evaluations
                                                                if isinstance(ev.value, int | float)}})
    else:
        sem = asyncio.Semaphore(MAX_CONCURRENCY)

        async def one(item):
            async with sem:
                try:
                    output = await task(item=item)
                except Exception as exc:
                    log.warning("experiment item failed: %s", exc)
                    return None
                evs = await evaluate(input=_field(item, "input"), output=output)
                return {"output": output, "scores": {ev.name: float(ev.value) for ev in evs}}

        results = [r for r in await asyncio.gather(*(one(i) for i in items)) if r]
    return {"label": label, "config": override or {}, **_aggregate(results), "experiment_url": url, "run_name": run_name}


def _compare(base: dict | None, cand: dict) -> tuple[dict, list[str]]:
    floor = mconfig.min_sample()
    caveats = []
    if cand["items"] < floor:
        caveats.append(f"Only {cand['items']} items were replayed (fewer than {floor}); treat this as a hint, not a result.")
    if cand["ok"] < cand["items"]:
        caveats.append(f"{cand['items'] - cand['ok']} candidate runs did not finish with status ok.")
    caveats.append("Replays are dry runs: mutating tools are not executed, and the agent's memory and cases are those "
                   "of today, not of the original turn.")
    if base is None:
        return {}, caveats
    scores = {}
    for name in sorted(set(base["scores"]) | set(cand["scores"])):
        b, c = base["scores"].get(name), cand["scores"].get(name)
        scores[name] = {"baseline": b, "candidate": c,
                        "delta": round(c["mean"] - b["mean"], 3) if b and c else None}
        if b and c and min(b["n"], c["n"]) < floor:
            caveats.append(f"Score {name} rests on n={min(b['n'], c['n'])}.")
    bc, cc = base["cost_per_turn_usd"], cand["cost_per_turn_usd"]
    return {"cost_per_turn_usd": {"baseline": bc, "candidate": cc,
                                  "ratio": round(cc / bc, 3) if bc and cc is not None else None},
            "ok_runs": {"baseline": f"{base['ok']}/{base['items']}", "candidate": f"{cand['ok']}/{cand['items']}"},
            "scores": scores}, caveats


async def run_experiment(agent_id: str, candidate_changes: dict, dataset: str | None = None, *, limit: int = 10,
                         include_baseline: bool = True, with_judges: bool = True, by: str = "system",
                         split: str = "all") -> dict:
    """Replay dataset items with the live config and with `candidate_changes`; return the comparison."""
    bad = [k for k in candidate_changes if k not in CANDIDATE_FIELDS]
    if bad or not candidate_changes:
        raise ValueError(f"candidate_changes must set some of {CANDIDATE_FIELDS}; cannot test {bad}")
    if candidate_changes.get("tier") not in (None, "senior", "mid", "junior"):
        raise ValueError("tier must be senior, mid or junior")
    if split not in SPLITS:
        raise ValueError(f"split must be one of {SPLITS}")
    limit = max(1, min(int(limit), MAX_ITEMS))
    with session() as s:
        agent = s.get(Agent, agent_id)
    if agent is None:
        raise ValueError(f"no agent {agent_id!r}")
    items, source = await asyncio.to_thread(load_items, agent_id, dataset, limit, split)
    if not items:
        raise ValueError(f"no items to replay for {agent_id}: it has no finished turns with an input yet. "
                         "Let it work first, or build the dataset with more history.")
    active = [e for e in evals.list_evaluators(active_only=True)
              if evals._targets(e, agent.id, agent.role) and (with_judges or e.kind == "code")]
    stamp = now().strftime("%m%d-%H%M%S")
    base = (await _run_arm(agent, "baseline", None, items, active, f"{agent_id} baseline v{agent.version} {stamp}")
            if include_baseline else None)
    cand = await _run_arm(agent, "candidate", dict(candidate_changes), items, active, f"{agent_id} candidate {stamp}")
    comparison, caveats = _compare(base, cand)
    seen = _used_before(agent_id)
    used = [{"id": item_id(i), "kind": (_field(i, "metadata") or {}).get("kind"), "split": split_of(i),
             "used_in_earlier_experiment": item_id(i) in seen} for i in items]
    repeats = sum(1 for u in used if u["used_in_earlier_experiment"])
    if repeats:
        caveats.append(f"{repeats} of {len(used)} items were already replayed in earlier experiments on this agent. If this "
                       "candidate was written after seeing those results, these items do not test it independently: "
                       'tune on split "dev" and confirm on split "holdout".')
    shown = {k: (f"(new prompt, {len(v)} chars)" if k == "system_prompt" else v) for k, v in candidate_changes.items()}
    result = {"agent_id": agent_id, "agent_version": agent.version, "dataset": source, "candidate_changes": shown,
              "split": split, "items_used": used,
              "baseline": base, "candidate": cand, "comparison": comparison, "caveats": caveats,
              "evaluators": [e.name for e in active]}
    with session() as s:
        rec = ExperimentRecord(agent_id=agent_id, agent_version=agent.version, dataset=source,
                               candidate=dict(candidate_changes), result=result, created_by=by)
        s.add(rec)
        s.flush()
        result["experiment_record_id"] = rec.id
    events.emit("experiment.completed", agent_id=by if by != "system" else None, subject_agent=agent_id,
                candidate=shown, comparison=comparison)
    await asyncio.to_thread(lf.flush)
    return result


def list_records(agent_id: str | None = None, limit: int = 20) -> list[dict]:
    with session() as s:
        q = select(ExperimentRecord).order_by(ExperimentRecord.id.desc()).limit(limit)
        if agent_id:
            q = q.where(ExperimentRecord.agent_id == agent_id)
        return [{"id": r.id, "agent_id": r.agent_id, "agent_version": r.agent_version, "dataset": r.dataset,
                 "created_by": r.created_by, "created_at": r.created_at.isoformat(), **r.result} for r in s.scalars(q)]
