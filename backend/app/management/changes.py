"""A memory of improvement attempts.

Every hire, config change and firing is recorded with its rationale and the effect that
was predicted before it was tried. Later the prediction is set against what was measured
for the config version the change produced. Attempts are grouped by a short label for
the recurring problem they address, across agents, and are never removed: a change that
made things worse or was reverted is exactly what the next attempt needs to see.
"""
from __future__ import annotations

import hashlib
import re

from sqlalchemy import select

from app.core.db import session
from app.management import mconfig, performance
from app.management.models import ChangeAttempt

DIRECTIONS = ("up", "down", "same")
LONG_TEXT_FIELDS = ("system_prompt",)
SAME_TOLERANCE = 0.05  # relative change below this counts as "same"


def problem_label(text: str | None) -> str | None:
    label = re.sub(r"[^a-z0-9]+", "_", (text or "").strip().lower()).strip("_")[:64]
    return label or None


def _fingerprint(value) -> str:
    return "text:" + hashlib.sha1(str(value).encode()).hexdigest()[:10] + f" ({len(str(value))} chars)"


def describe_changes(agent, changes: dict) -> dict:
    """{field: [old, new]} for the fields that really change; long texts become fingerprints."""
    out = {}
    for k, new in changes.items():
        old = getattr(agent, k, None)
        if old != new:
            out[k] = [_fingerprint(old), _fingerprint(new)] if k in LONG_TEXT_FIELDS else [old, new]
    return out


def record(*, agent_id: str, kind: str, by: str, reason: str, expected_effect: str, from_version: int | None = None,
           to_version: int | None = None, changes: dict | None = None, problem: str | None = None,
           expected_metric: str | None = None, expected_direction: str | None = None,
           measured_before: dict | None = None) -> int:
    with session() as s:
        row = ChangeAttempt(agent_id=agent_id, kind=kind, made_by=by, reason=reason, expected_effect=expected_effect.strip(),
                            from_version=from_version, to_version=to_version, changes=changes or {},
                            problem=problem_label(problem), expected_metric=(expected_metric or None),
                            expected_direction=expected_direction if expected_direction in DIRECTIONS else None,
                            measured_before=measured_before or {})
        s.add(row)
        s.flush()
        return row.id


def _metric(numbers: dict, name: str) -> tuple[float | None, int | None]:
    """A metric by name from a snapshot or a report: a top-level number or a score's mean. Returns (value, n)."""
    if name in (numbers.get("scores") or {}):
        sc = numbers["scores"][name]
        return sc.get("mean"), sc.get("n")
    value = numbers.get(name)
    if value is None and name == "draft_approval_rate":  # a full report keeps it under mail
        author = (numbers.get("mail") or {}).get("as_author") or {}
        value = author.get("approval_rate")
        return (float(value), author.get("approved", 0) + author.get("rejected", 0)) if value is not None else (None, None)
    return (float(value), numbers.get("turns")) if isinstance(value, int | float) else (None, None)


def _verdict(before: float | None, after: float | None, n: int | None, direction: str | None) -> str:
    if after is None:
        return "not measured yet"
    if n is not None and n < mconfig.min_sample():
        hint = f"too few turns to tell (n={n})"
    else:
        hint = ""
    if before is None or direction is None:
        return hint or "measured, no prediction to check against"
    scale = max(abs(before), 1e-9)
    moved = "same" if abs(after - before) / scale < SAME_TOLERANCE else ("up" if after > before else "down")
    outcome = "as predicted" if moved == direction else f"not as predicted: went {moved}, predicted {direction}"
    return f"{outcome}; {hint}" if hint else outcome


def _reverted_in(row: ChangeAttempt, later: list[ChangeAttempt]) -> int | None:
    for other in later:
        for field, pair in (row.changes or {}).items():
            new = (other.changes or {}).get(field)
            if isinstance(pair, list) and isinstance(new, list) and len(pair) == 2 and len(new) == 2 and new[1] == pair[0]:
                return other.to_version
    return None


def _view(row: ChangeAttempt, siblings: list[ChangeAttempt], observe: bool) -> dict:
    out = {"attempt_id": row.id, "agent_id": row.agent_id, "kind": row.kind, "at": row.created_at.isoformat(),
           "by": row.made_by, "versions": [row.from_version, row.to_version], "changes": row.changes,
           "problem": row.problem, "reason": row.reason[:400],
           "predicted": {"effect": row.expected_effect, "metric": row.expected_metric, "direction": row.expected_direction}}
    later = [o for o in siblings if o.agent_id == row.agent_id and o.id > row.id]
    reverted = _reverted_in(row, later)
    if reverted is not None:
        out["reverted_in_version"] = reverted
    if not observe or row.to_version is None or row.kind == "fire":
        return out
    after = performance.agent_report(row.agent_id, row.to_version)
    before = row.measured_before or {}
    observed = {"turns": after["turns"], "cost_per_turn_usd": {"before": before.get("cost_per_turn_usd"), "after": after["cost_per_turn_usd"]},
                "tool_error_rate": {"before": before.get("tool_error_rate"), "after": after["tool_error_rate"]},
                "scores": {name: {"before": (before.get("scores") or {}).get(name), "after": after["scores"].get(name)}
                           for name in sorted(set(before.get("scores") or {}) | set(after["scores"]))}}
    if row.expected_metric:
        b, _ = _metric(before, row.expected_metric)
        a, n = _metric(after, row.expected_metric)
        observed["predicted_metric"] = {"name": row.expected_metric, "before": b, "after": a, "n_after": n,
                                        "outcome": _verdict(b, a, n, row.expected_direction)}
    elif after["turns"] < mconfig.min_sample():
        observed["note"] = f"only {after['turns']} turns on this version so far"
    out["observed"] = observed
    return out


def history(agent_id: str | None = None, problem: str | None = None, limit: int = 5, observe: bool = True) -> list[dict]:
    """Past attempts, newest first, each with what was predicted and what was measured afterwards."""
    label = problem_label(problem)
    with session() as s:
        q = select(ChangeAttempt).order_by(ChangeAttempt.id.desc())
        if agent_id:
            q = q.where(ChangeAttempt.agent_id == agent_id)
        if label:
            q = q.where(ChangeAttempt.problem == label)
        rows = list(s.scalars(q.limit(limit)))
        agents = {r.agent_id for r in rows}
        siblings = list(s.scalars(select(ChangeAttempt).where(ChangeAttempt.agent_id.in_(agents)))) if agents else []
    return [_view(r, siblings, observe) for r in rows]


def known_problems() -> dict[str, int]:
    """Problem labels used so far, with how many attempts each has had."""
    out: dict[str, int] = {}
    with session() as s:
        for label in s.scalars(select(ChangeAttempt.problem).where(ChangeAttempt.problem.is_not(None))):
            out[label] = out.get(label, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))
