"""Human and manager judgements as Langfuse scores, next to the work they judged.

- `ceo_review`: written by record_review on the reviewed agent's recent turn traces.
- `draft_review`: a periodic sweep puts every decided mail draft (approved 1, rejected 0, by a manager or
  the founder) on the trace of the author's turn that wrote the draft.

These are judgements of people and managers, not evaluator measurements: reports leave them out of the
score averages (the CEO must not grade itself through its own reviews, and draft outcomes already have
their own block in agent_performance), and they have nothing to do with the developer benchmark."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select

from app.core.db import session
from app.management import langfuse_client as lf
from app.management.models import EvaluatorRun
from app.runtime.models import Turn

JUDGEMENT_SCORES = {"ceo_review", "draft_review"}
RATING_VALUE = {"good": 1.0, "mixed": 0.5, "poor": 0.0}
MAX_REVIEW_TRACES = 5


def score_review(review_id: int, subject_agent: str, since: datetime, rating: str, verdict: str, decision: str,
                 reviewer: str) -> list[str]:
    """Put the review on the subject's most recent turn traces since `since`. Returns the trace ids."""
    with session() as s:
        traces = [t.trace_id for t in s.scalars(
            select(Turn).where(Turn.agent_id == subject_agent, Turn.dry_run.is_(False), Turn.trace_id.is_not(None),
                               Turn.started_at >= since).order_by(Turn.id.desc()).limit(MAX_REVIEW_TRACES))]
    comment = f"{verdict}\nDecision: {decision}"[:1000]
    for tid in traces:
        lf.create_score(tid, "ceo_review", RATING_VALUE[rating], comment, score_id=f"{tid}-ceo_review-{review_id}",
                        metadata={"review_id": review_id, "reviewer": reviewer, "rating": rating,
                                  "agent_id": subject_agent})
    return traces


def author_trace(agent_id: str, at: datetime) -> str | None:
    """The trace of the author's turn that was running when the draft was written."""
    with session() as s:
        t = s.scalars(select(Turn).where(Turn.agent_id == agent_id, Turn.dry_run.is_(False), Turn.trace_id.is_not(None),
                                         Turn.started_at <= at).order_by(Turn.started_at.desc()).limit(1)).first()
        if t is None or (t.finished_at is not None and t.finished_at + timedelta(seconds=5) < at):
            return None
        return t.trace_id


def sweep_drafts(limit: int = 50) -> int:
    """Score decided drafts not scored yet. Idempotent (local mirror and a stable score id)."""
    try:
        from app.mail.models import MailDraft
    except ImportError:
        return 0
    with session() as s:
        done = set(s.scalars(select(EvaluatorRun.subject_key).where(EvaluatorRun.evaluator == "draft_review")))
        drafts = [d for d in s.scalars(select(MailDraft).where(MailDraft.status.in_(("approved", "rejected")),
                                                               MailDraft.decided_at.is_not(None)).order_by(MailDraft.id))
                  if f"draft-{d.id}" not in done][:limit]
    n = 0
    for d in drafts:
        tid = author_trace(d.agent_id, d.created_at)
        value = 1.0 if d.status == "approved" else 0.0
        comment = (f"{d.status} by {d.decided_by or 'unknown'}: {d.note or '(no note)'}")[:1000]
        if tid:
            lf.create_score(tid, "draft_review", value, comment, score_id=f"{tid}-draft_review-{d.id}",
                            metadata={"draft_id": d.id, "reviewer": d.decided_by, "agent_id": d.agent_id,
                                      "subject": d.subject[:200]})
        with session() as s:
            s.add(EvaluatorRun(evaluator="draft_review", evaluator_version=1, subject_key=f"draft-{d.id}", trace_id=tid,
                               agent_id=d.agent_id, value=value, comment=comment[:2000]))
        n += 1
    if n:
        lf.flush()
    return n
