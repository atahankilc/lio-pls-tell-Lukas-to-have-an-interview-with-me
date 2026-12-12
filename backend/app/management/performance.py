"""Performance reports: what each agent costs and how well it does its job.

Numbers come from Langfuse (cost, tokens, latency, tool errors, scores per trace) and
are joined with the local `turns` table by trace id. A turn that Langfuse does not
have (tracing off, not ingested yet) is taken from the local row, so a report never
silently loses work; `sources` in every report says how many turns came from where.
Cases and money at stake come from the `cases` table.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent, AgentVersion, Case, now
from app.management import langfuse_client as lf
from app.management import mconfig
from app.management.models import EvaluatorRun, Review
from app.runtime.models import Turn

OPEN_STATUSES_EXCLUDED = ("resolved", "dropped")
_CACHE_TTL = 30.0
_cache: dict[tuple, tuple[float, dict]] = {}


@dataclass
class TurnStat:
    key: str  # trace id, or "turn-<id>" for an untraced turn
    agent_id: str
    version: int | None = None
    tier: str | None = None
    role: str | None = None
    model: str | None = None
    trigger: str | None = None
    status: str = "ok"
    started_at: datetime | None = None
    latency_s: float | None = None
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    llm_calls: int = 0
    tool_calls: int = 0
    tool_errors: int = 0
    trace_id: str | None = None
    turn_id: int | None = None
    source: str = "local"  # local | langfuse | both
    input_text: str = ""
    summary: str = ""
    tool_log: list | None = None  # [{"name", "input", "ok", "result"}] from the turn log, when there is one


def clear_cache() -> None:
    _cache.clear()


def _lf_window(agent_id: str | None, since: datetime, until: datetime | None) -> dict:
    """Langfuse window with a short cache: the UI polls and the CEO asks several times per turn."""
    key = (agent_id, int(since.timestamp() // 60), int(until.timestamp() // 60) if until else None)
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < _CACHE_TTL:
        return hit[1]
    data = lf.window(agent_id, since, until)
    if data["enabled"]:
        _cache[key] = (time.monotonic(), data)
    return data


def collect_turns(agent_id: str | None = None, since: datetime | None = None, until: datetime | None = None,
                  version: int | None = None) -> tuple[list[TurnStat], dict]:
    """Finished production turns (no experiments, no synthetic traces unless the agent id asked
    for is itself synthetic). Returns (turns newest first, info about sources)."""
    since = since or now() - timedelta(hours=24)
    stats: dict[str, TurnStat] = {}
    with session() as s:
        q = select(Turn).where(Turn.dry_run.is_(False), Turn.status != "running", Turn.started_at >= since)
        if until:
            q = q.where(Turn.started_at < until)
        if agent_id:
            q = q.where(Turn.agent_id == agent_id)
        for t in s.scalars(q):
            key = t.trace_id or f"turn-{t.id}"
            latency = (t.finished_at - t.started_at).total_seconds() if t.finished_at else None
            stats[key] = TurnStat(
                key=key, agent_id=t.agent_id, version=t.agent_version, tier=t.tier, model=t.model, trigger=t.trigger,
                status=t.status, started_at=t.started_at, latency_s=latency, cost_usd=t.cost_usd or 0.0,
                input_tokens=t.input_tokens, output_tokens=t.output_tokens, llm_calls=t.llm_calls,
                tool_calls=t.tool_calls, tool_errors=t.tool_errors, trace_id=t.trace_id, turn_id=t.id,
                input_text=t.input_text or "", summary=t.summary or "",
                # An empty log on a turn that made tool calls is a row from before the log existed.
                tool_log=list(t.tool_call_log or []) if (t.tool_call_log or not t.tool_calls) else None)
    data = _lf_window(agent_id, since, until)
    want_synthetic = bool(agent_id and agent_id.startswith(lf.SYNTHETIC_PREFIX))
    # One Langfuse project can hold traces of other processes (test runs, a benchmark copy, another
    # database). A trace only becomes a turn of this company if its agent exists in this database.
    with session() as s:
        ours = set(s.scalars(select(Agent.id)))
    for lt in data["turns"]:
        if lt["experiment"] or (lt["synthetic"] and not want_synthetic) or not lt["agent_id"]:
            continue
        st = stats.get(lt["trace_id"])
        if st is None and lt["agent_id"] not in ours and not (want_synthetic and lt["synthetic"]):
            continue
        if st is None:
            st = stats[lt["trace_id"]] = TurnStat(key=lt["trace_id"], agent_id=lt["agent_id"], trace_id=lt["trace_id"],
                                                  status=lt["status"], source="langfuse", trigger=lt["trigger"],
                                                  started_at=lt["started_at"])
        else:
            st.source = "both"
        # Langfuse is the authority for what a turn cost and how long it took.
        st.version = st.version if st.version is not None else lt["version"]
        st.tier, st.role, st.model = st.tier or lt["tier"], lt["role"], st.model or lt["model"]
        if lt["llm_calls"]:
            st.cost_usd = lt["cost_usd"] or st.cost_usd
            st.input_tokens, st.output_tokens = lt["input_tokens"] or st.input_tokens, lt["output_tokens"] or st.output_tokens
            st.llm_calls = lt["llm_calls"]
        if st.source == "langfuse":
            st.tool_calls, st.tool_errors = lt["tool_calls"], lt["tool_errors"]
        st.latency_s = lt["latency_s"] if lt["latency_s"] is not None else st.latency_s
    out = [t for t in stats.values() if version is None or t.version == version]
    out.sort(key=lambda t: t.started_at or since, reverse=True)
    info = {"langfuse_enabled": data["enabled"], "truncated": data["truncated"], "other_cost": data["other_cost"]}
    return out, info


BENCHMARK_SCORES = {"finding_recall", "finding_recall_weighted", "finding_recall_money", "finding_precision", "run_cost_usd"}


def collect_scores(turns: list[TurnStat], since: datetime, until: datetime | None = None) -> dict[str, dict[str, float]]:
    """Numeric scores per turn key: {key: {score name: value}}. Langfuse first, local mirror fills gaps."""
    keys = {t.key for t in turns}
    out: dict[str, dict[str, float]] = {}
    if not keys:
        return out
    # D-033: only the current version of each evaluator counts (scores of two versions are never pooled),
    # and a judge counts only while its current version is calibrated.
    from app.evals import calibration
    usable = calibration.usable_versions()
    with session() as s:
        for r in s.scalars(select(EvaluatorRun).where(EvaluatorRun.subject_key.in_(keys), EvaluatorRun.value.is_not(None))
                           .order_by(EvaluatorRun.id)):
            if usable.get(r.evaluator) != r.evaluator_version:
                continue
            out.setdefault(r.subject_key, {})[r.evaluator] = float(r.value)
    from app.management.judgements import JUDGEMENT_SCORES

    registry = calibration.registry_names()
    for sc in lf.scores(since=since - timedelta(minutes=5), until=None):
        # Evaluator measurements only: reviews and draft decisions are judgements shown in the traces, and
        # benchmark scores never live on turn traces (and are dropped here by name as well). Registry
        # evaluators come from the local mirror above, where their version is known.
        if sc["name"] in JUDGEMENT_SCORES or sc["name"] in BENCHMARK_SCORES or sc["name"] in registry:
            continue
        if sc["name"] == calibration.MAIL_JUDGE and not calibration.is_calibrated(calibration.MAIL_JUDGE):
            continue
        if sc["trace_id"] in keys and isinstance(sc["value"], int | float):
            out.setdefault(sc["trace_id"], {})[sc["name"]] = float(sc["value"])
    return out


def _aggregate_scores(turns: list[TurnStat], per_turn: dict[str, dict[str, float]]) -> dict[str, dict]:
    acc: dict[str, list[float]] = {}
    for t in turns:
        for name, value in per_turn.get(t.key, {}).items():
            acc.setdefault(name, []).append(value)
    return {name: {"mean": round(sum(v) / len(v), 3), "n": len(v)} for name, v in sorted(acc.items())}


def summarise(turns: list[TurnStat], per_turn_scores: dict[str, dict[str, float]] | None = None) -> dict:
    n = len(turns)
    cost = sum(t.cost_usd for t in turns)
    tool_calls = sum(t.tool_calls for t in turns)
    tool_errors = sum(t.tool_errors for t in turns)
    lat = sorted(t.latency_s for t in turns if t.latency_s is not None)
    statuses: dict[str, int] = {}
    for t in turns:
        statuses[t.status] = statuses.get(t.status, 0) + 1
    sources: dict[str, int] = {}
    for t in turns:
        sources[t.source] = sources.get(t.source, 0) + 1
    return {
        "turns": n, "statuses": statuses,
        "cost_usd": round(cost, 4), "cost_per_turn_usd": round(cost / n, 4) if n else None,
        "input_tokens": sum(t.input_tokens for t in turns), "output_tokens": sum(t.output_tokens for t in turns),
        "llm_calls": sum(t.llm_calls for t in turns),
        "latency_avg_s": round(sum(lat) / len(lat), 1) if lat else None,
        "latency_median_s": round(lat[len(lat) // 2], 1) if lat else None,
        "tool_calls": tool_calls, "tool_errors": tool_errors,
        "tool_error_rate": round(tool_errors / tool_calls, 3) if tool_calls else None,
        "scores": _aggregate_scores(turns, per_turn_scores or {}),
        "sources": sources,
    }


def _version_window(agent_id: str, version: int) -> tuple[datetime | None, datetime | None]:
    """When a config version was live: from its own row to the next version's row."""
    with session() as s:
        rows = {v.version: v.created_at for v in s.scalars(select(AgentVersion).where(AgentVersion.agent_id == agent_id))}
    return rows.get(version), rows.get(version + 1)


def case_stats(agent_id: str, since: datetime, until: datetime | None = None) -> dict:
    """Cases the agent opened and resolved in the window, and the money at stake in them."""
    with session() as s:
        opened = list(s.scalars(select(Case).where(Case.created_by == agent_id, Case.created_at >= since,
                                                   *([Case.created_at < until] if until else []))))
        resolved = list(s.scalars(select(Case).where(Case.owner_agent_id == agent_id, Case.status == "resolved",
                                                     Case.updated_at >= since,
                                                     *([Case.updated_at < until] if until else []))))
        open_now = list(s.scalars(select(Case).where(Case.owner_agent_id == agent_id,
                                                     Case.status.notin_(OPEN_STATUSES_EXCLUDED))))

    def money(cases: list[Case]) -> dict[str, float]:
        out: dict[str, float] = {}
        for c in cases:
            if c.value_amount is not None:
                cur = c.value_currency or "unknown"
                out[cur] = round(out.get(cur, 0.0) + float(c.value_amount), 2)
        return out

    return {"opened": len(opened), "resolved": len(resolved), "open_now": len(open_now),
            "value_opened": money(opened), "value_resolved": money(resolved), "value_open_now": money(open_now)}


def agent_report(agent_id: str, version: int | None = None, window_hours: float = 24) -> dict:
    """One agent, optionally one config version of it (then the window is that version's lifetime)."""
    since, until = now() - timedelta(hours=window_hours), None
    if version is not None:
        v_from, v_to = _version_window(agent_id, version)
        since, until = v_from or since, v_to
    turns, info = collect_turns(agent_id, since, until, version)
    scores = collect_scores(turns, since, until)
    with session() as s:
        a = s.get(Agent, agent_id)
        agent = ({"name": a.name, "title": a.title, "role": a.role, "tier": a.tier, "model": a.model, "status": a.status,
                  "current_version": a.version} if a else {})
    versions: dict[int, int] = {}
    for t in turns:
        if t.version is not None:
            versions[t.version] = versions.get(t.version, 0) + 1
    report = {"agent_id": agent_id, **agent, "version_filter": version,
              "window": {"from": since.isoformat(), "to": (until or now()).isoformat()},
              **summarise(turns, scores), "turns_by_version": dict(sorted(versions.items())),
              "cases": case_stats(agent_id, since, until), "mail": _mail(agent_id, since, until), "langfuse": lf.status()}
    if info["truncated"]:
        report["note"] = "Langfuse returned more rows than the cap; numbers cover the newest part of the window."
    return report


def _mail(agent_id: str, since: datetime, until: datetime | None) -> dict:
    from app.management.mailstats import mail_stats

    try:
        return mail_stats(agent_id, since, until)
    except Exception as e:  # mail numbers are a bonus; a broken mail table must not break the report
        return {"error": f"{type(e).__name__}: {e}"[:200]}


def _delta(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else round(b - a, 4)


def compare_versions(agent_id: str, v1: int, v2: int) -> dict:
    """Two config versions of one agent side by side, with what changed and honest sample sizes."""
    r1, r2 = agent_report(agent_id, v1), agent_report(agent_id, v2)
    with session() as s:
        rows = {v.version: v for v in s.scalars(select(AgentVersion).where(AgentVersion.agent_id == agent_id,
                                                                            AgentVersion.version.in_((v1, v2))))}
    changed = {}
    if v1 in rows and v2 in rows:
        s1, s2 = rows[v1].snapshot, rows[v2].snapshot
        for k in sorted(set(s1) | set(s2)):
            if s1.get(k) != s2.get(k):
                changed[k] = "(text changed)" if k == "system_prompt" else [s1.get(k), s2.get(k)]
    score_delta = {}
    for name in sorted(set(r1["scores"]) | set(r2["scores"])):
        a, b = r1["scores"].get(name), r2["scores"].get(name)
        score_delta[name] = {"v1": a, "v2": b, "delta": _delta(a and a["mean"], b and b["mean"])}
    floor = mconfig.min_sample()
    caveats = []
    for label, r in ((f"v{v1}", r1), (f"v{v2}", r2)):
        if r["turns"] < floor:
            caveats.append(f"{label} has only {r['turns']} turns (fewer than {floor}); differences are not reliable yet.")
        for name, sc in r["scores"].items():
            if sc["n"] < floor:
                caveats.append(f"{label} score {name} rests on n={sc['n']}.")
    c1, c2 = r1["cost_per_turn_usd"], r2["cost_per_turn_usd"]
    keep = ("turns", "statuses", "cost_usd", "cost_per_turn_usd", "input_tokens", "output_tokens", "latency_avg_s",
            "tool_error_rate", "scores", "cases", "window", "sources")
    return {"agent_id": agent_id, "changed": changed, "reason_for_v2": rows[v2].reason if v2 in rows else None,
            f"v{v1}": {k: r1[k] for k in keep}, f"v{v2}": {k: r2[k] for k in keep},
            "delta": {"cost_per_turn_usd": _delta(c1, c2),
                      "cost_per_turn_ratio": round(c2 / c1, 3) if c1 and c2 is not None else None,
                      "latency_avg_s": _delta(r1["latency_avg_s"], r2["latency_avg_s"]),
                      "tool_error_rate": _delta(r1["tool_error_rate"], r2["tool_error_rate"]), "scores": score_delta},
            "caveats": caveats}


def team_report(window_hours: float = 24) -> dict:
    """Every agent in one table, most expensive first, from one Langfuse query."""
    since = now() - timedelta(hours=window_hours)
    turns, info = collect_turns(None, since)
    scores = collect_scores(turns, since)
    with session() as s:
        agents = list(s.scalars(select(Agent).order_by(Agent.created_at)))
    by_agent: dict[str, list[TurnStat]] = {}
    for t in turns:
        by_agent.setdefault(t.agent_id, []).append(t)
    rows = []
    for a in agents:
        mine = by_agent.get(a.id, [])
        if a.status == "fired" and not mine:
            continue
        cases = case_stats(a.id, since)
        rows.append({"agent_id": a.id, "name": a.name, "title": a.title, "role": a.role, "tier": a.tier,
                     "status": a.status, "version": a.version, **summarise(mine, scores),
                     "cases_opened": cases["opened"], "cases_resolved": cases["resolved"],
                     "cases_open_now": cases["open_now"], "value_opened": cases["value_opened"]})
    rows.sort(key=lambda r: r["cost_usd"], reverse=True)
    known = [t for t in turns if t.agent_id in {a.id for a in agents}]
    return {"window_hours": window_hours, "agents": rows, "total": summarise(known, scores),
            "other_llm_cost_usd": {k: round(v, 4) for k, v in sorted(info["other_cost"].items(), key=lambda kv: -kv[1])},
            "langfuse": lf.status(),
            **({"note": "Langfuse returned more rows than the cap; shorten the window."} if info["truncated"] else {})}


# --------------------------------------------------------------------------- budget


def _provider_of(model: str) -> str:
    from app.runtime.llm_common import PRICES, find_price

    if ":" in model:
        return model.split(":", 1)[0]
    for provider in PRICES:
        if find_price(provider, model):
            return provider
    return "unknown"


def budget(since: datetime | None = None) -> dict:
    """Spend per provider against its limit. Langfuse sees every traced LLM call (turns, judges,
    experiments, extraction); the local turn log is the floor when Langfuse is behind or off."""
    from app.runtime import scheduler

    since = since or now() - timedelta(days=30)
    limits = mconfig.budget_limits()
    traced: dict[str, float] = {}
    by_model = lf.cost_by_model(since)
    for model, cost in by_model.items():
        p = _provider_of(model)
        traced[p] = traced.get(p, 0.0) + cost
    local = scheduler.spend_by_provider()
    warn = mconfig.budget_warn_ratio()
    providers = {}
    for p in sorted(set(limits) | set(traced) | set(local)):
        spent = max(traced.get(p, 0.0), local.get(p, 0.0))
        limit = limits.get(p)
        providers[p] = {"limit_usd": limit, "spent_usd": round(spent, 4),
                        "spent_traced_usd": round(traced.get(p, 0.0), 4), "spent_turn_log_usd": round(local.get(p, 0.0), 4),
                        "remaining_usd": round(limit - spent, 4) if limit is not None else None,
                        "used_ratio": round(spent / limit, 3) if limit else None,
                        "warning": bool(limit and spent / limit >= warn)}
    total_limit = sum(limits.values())
    total_spent = sum(p["spent_usd"] for p in providers.values())
    return {"providers": providers, "total": {"limit_usd": total_limit, "spent_usd": round(total_spent, 4),
                                              "remaining_usd": round(total_limit - total_spent, 4)},
            "by_model_usd": {k: round(v, 4) for k, v in by_model.items()}, "warn_ratio": warn, "langfuse": lf.status()}


# --------------------------------------------------------------------------- reviews


def snapshot(agent_id: str, window_hours: float = 24) -> dict:
    """The compact set of numbers stored with a decision or a review."""
    r = agent_report(agent_id, None, window_hours)
    return {"at": now().isoformat(), "window_hours": window_hours, "version": r.get("current_version"),
            "tier": r.get("tier"), "turns": r["turns"], "cost_usd": r["cost_usd"],
            "cost_per_turn_usd": r["cost_per_turn_usd"], "latency_avg_s": r["latency_avg_s"],
            "tool_error_rate": r["tool_error_rate"], "scores": r["scores"],
            "cases_opened": r["cases"]["opened"], "cases_resolved": r["cases"]["resolved"],
            "value_opened": r["cases"]["value_opened"],
            "draft_approval_rate": (r.get("mail") or {}).get("as_author", {}).get("approval_rate"),
            "mail_autonomy": (r.get("mail") or {}).get("autonomy")}


def snapshot_line(snap: dict) -> str:
    scores = ", ".join(f"{k}={v['mean']} (n={v['n']})" for k, v in snap["scores"].items()) or "no scores yet"
    return (f"v{snap['version']} {snap['tier']}: {snap['turns']} turns in {snap['window_hours']:g}h, "
            f"${snap['cost_per_turn_usd'] if snap['cost_per_turn_usd'] is not None else 0}/turn, "
            f"tool error rate {snap['tool_error_rate']}, {scores}")


def last_review(agent_id: str) -> Review | None:
    with session() as s:
        return s.scalars(select(Review).where(Review.subject_agent == agent_id).order_by(Review.id.desc()).limit(1)).first()


def since_last_review(agent_id: str, current: dict | None = None) -> dict | None:
    """Did the last decision work? The numbers stored at the last review next to today's."""
    prev = last_review(agent_id)
    if prev is None:
        return None
    cur = current or snapshot(agent_id)
    then = prev.measured or {}
    score_change = {}
    for name in sorted(set(then.get("scores", {})) | set(cur["scores"])):
        a, b = then.get("scores", {}).get(name), cur["scores"].get(name)
        score_change[name] = {"then": a, "now": b, "delta": _delta(a and a["mean"], b and b["mean"])}
    return {"review_id": prev.id, "reviewed_at": prev.created_at.isoformat(), "verdict": prev.verdict,
            "decision": prev.decision, "version_then": then.get("version"), "version_now": cur["version"],
            "cost_per_turn_usd": {"then": then.get("cost_per_turn_usd"), "now": cur["cost_per_turn_usd"],
                                  "delta": _delta(then.get("cost_per_turn_usd"), cur["cost_per_turn_usd"])},
            "tool_error_rate": {"then": then.get("tool_error_rate"), "now": cur["tool_error_rate"]},
            "scores": score_change, "turns_now": cur["turns"]}


def review_dict(r: Review) -> dict:
    return {"id": r.id, "subject_agent": r.subject_agent, "subject_version": r.subject_version, "reviewer": r.reviewer,
            "verdict": r.verdict, "metrics": r.metrics, "measured": r.measured, "decision": r.decision,
            "created_at": r.created_at.isoformat()}


def turn_dict(t: TurnStat) -> dict:
    d = asdict(t)
    d.pop("tool_log", None)
    d["started_at"] = t.started_at.isoformat() if t.started_at else None
    return d
