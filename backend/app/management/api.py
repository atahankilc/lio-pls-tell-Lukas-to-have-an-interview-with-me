"""Management routes for the UI. Plain `def` handlers: they call Langfuse synchronously
and FastAPI runs them in its thread pool."""
from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.core.db import session
from app.core.models import Agent
from app.management import evaluators as evals
from app.management import experiments, performance
from app.management.models import Review

router = APIRouter(prefix="/api/management", tags=["management"])


@router.get("/performance")
def get_performance(agent_id: str | None = None, version: int | None = None, window_hours: float = 24):
    """Without `agent_id`: the team table sorted by cost. With it: one agent, optionally one version."""
    if agent_id is None:
        return performance.team_report(window_hours)
    with session() as s:
        if s.get(Agent, agent_id) is None:
            raise HTTPException(404, "no such agent")
    report = performance.agent_report(agent_id, version, window_hours)
    report["since_last_review"] = performance.since_last_review(agent_id)
    return report


@router.get("/performance/compare")
def get_compare(agent_id: str, v1: int, v2: int):
    return performance.compare_versions(agent_id, v1, v2)


@router.get("/reviews")
def get_reviews(agent_id: str | None = None, limit: int = 50):
    with session() as s:
        q = select(Review).order_by(Review.id.desc()).limit(min(limit, 200))
        if agent_id:
            q = q.where(Review.subject_agent == agent_id)
        return [performance.review_dict(r) for r in s.scalars(q)]


@router.get("/evaluators")
def get_evaluators():
    recent = evals.stats()
    return [evals.evaluator_dict(e) | {"recent": recent.get(e.name)} for e in evals.list_evaluators()]


@router.get("/budget")
def get_budget():
    return performance.budget()


@router.get("/changes")
def get_changes(agent_id: str | None = None, problem: str | None = None, limit: int = 20):
    """Improvement attempts with predicted and observed effect, newest first."""
    from app.management import changes

    return {"problems": changes.known_problems(), "attempts": changes.history(agent_id, problem, min(limit, 50))}


@router.get("/experiments")
def get_experiments(agent_id: str | None = None, limit: int = 20):
    return experiments.list_records(agent_id, min(limit, 100))
