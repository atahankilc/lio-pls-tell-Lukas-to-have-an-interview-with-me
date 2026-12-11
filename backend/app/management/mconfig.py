"""Knobs of the management loop. Read from the environment at call time (the main
session may move them into `app.core.config.settings` later; names stay the same)."""
import os


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def max_headcount() -> int:
    """Most agents the company may have at once, CEO included."""
    return _int("MAX_HEADCOUNT", 8)


def cooldown_minutes() -> int:
    """Minimum time between two config changes to the same agent, so effects can be measured."""
    return _int("AGENT_CHANGE_COOLDOWN_MINUTES", 20)


def ceo_review_minutes() -> int:
    return _int("CEO_REVIEW_EVERY_MINUTES", 20)


def ceo_tier() -> str:
    tier = os.environ.get("CEO_TIER", "senior")
    return tier if tier in ("senior", "mid", "junior") else "senior"


def eval_interval_seconds() -> int:
    """How often the background runner applies evaluators to new turns. 0 = never."""
    return _int("EVAL_INTERVAL_SECONDS", 120)


def eval_batch() -> int:
    """Turns looked at per background run."""
    return _int("EVAL_BATCH", 10)


def budget_limits() -> dict[str, float]:
    """USD per provider (see .claude/context/providers.md)."""
    return {"anthropic": _float("BUDGET_ANTHROPIC_USD", 100.0), "openai": _float("BUDGET_OPENAI_USD", 150.0)}


def budget_warn_ratio() -> float:
    return _float("BUDGET_WARN_RATIO", 0.6)


def min_sample() -> int:
    """Below this many turns a comparison is flagged as not reliable."""
    return _int("MIN_SAMPLE_FOR_COMPARISON", 5)
