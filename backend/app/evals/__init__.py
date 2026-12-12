"""Evals (D-033, foundations §6): hard checks in code, version-aware scores, gold sets with labelled
sources, calibrated judges, the outcome funnel. See docs/architecture.md, "Evals: step 4"."""
import asyncio
import logging
import os

from app.evals import checks, models  # noqa: F401  (tables)
from app.evals.api import router  # noqa: F401

log = logging.getLogger("evals")

# Replaced by code checks (D-033): kept in the registry for history, no longer run.
RETIRED = {"evidence_cited": "evidence_in_source", "approval_rule_respected": "decision_respected",
           "email_quality": "mail_check"}

checks.register()


def sync_registry() -> dict:
    """Add the code checks to the evaluator registry, keep their versions in step with CHECK_VERSIONS, and
    switch off the evaluators they replace (only those nobody but the system created)."""
    from sqlalchemy import select

    from app.core.db import session
    from app.management import evaluators
    from app.management.models import Evaluator
    added, retired = [], []
    have = {e.name: e for e in evaluators.list_evaluators()}
    for name, (_, applies, description) in checks.CHECKS.items():
        if name not in have:
            evaluators.create_evaluator(name=name, kind="code", check_name=name, applies_to=applies,
                                        description=description, by="system", emit=False)
            added.append(name)
    with session() as s:
        for e in s.scalars(select(Evaluator)):
            want = checks.CHECK_VERSIONS.get(e.name)
            if e.kind == "code" and want and e.version < want:
                e.version = want
            if e.name in RETIRED and e.active and e.created_by == "system":
                e.active = False
                e.description = f"{e.description} Retired: replaced by {RETIRED[e.name]} (D-033)."
                retired.append(e.name)
    return {"added": added, "retired": retired}


async def _daily() -> None:
    """Today's outcome snapshot per customer, checked every hour."""
    from datetime import date

    from sqlalchemy import select

    from app.core.db import session
    from app.core.models import Customer
    from app.evals import funnel
    from app.evals.models import OutcomeSnapshot
    while True:
        try:
            today = date.today().isoformat()
            with session() as s:
                ids = [c.id for c in s.scalars(select(Customer))]
                done = set(s.scalars(select(OutcomeSnapshot.customer_id).where(OutcomeSnapshot.day == today)))
            for cid in ids:
                if cid not in done:
                    await asyncio.to_thread(funnel.snapshot, cid, today)
        except Exception:
            log.warning("outcome snapshot failed", exc_info=True)
        await asyncio.sleep(3600)


def startup() -> None:
    from app.management import evaluators
    evaluators.seed_defaults()
    r = sync_registry()
    if r["added"] or r["retired"]:
        log.info("evaluator registry: %s", r)
    if os.environ.get("MOCK_WORLD") != "1" and os.environ.get("EVALS_DAILY", "1") != "0":
        try:
            asyncio.get_running_loop().create_task(_daily())
        except RuntimeError:
            pass
