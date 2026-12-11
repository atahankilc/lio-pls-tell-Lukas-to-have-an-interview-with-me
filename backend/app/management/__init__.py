"""Management loop: the CEO runs the company from Langfuse evidence.

    langfuse_client  read traces, scores, costs; write scores, datasets
    performance      reports per agent, version and team; budget; review history
    evaluators       registry, code checks, LLM judges, the runner
    experiments      datasets from real turns; replay against a candidate config
    guardrails       limits enforced in code
    tools            what the CEO (or an HR-like hire) can call
    seed             the CEO and the starting evaluators
"""
import asyncio
import logging

from app.management import models, tools  # noqa: F401  (tables and tools register on import)
from app.management.api import router  # noqa: F401

log = logging.getLogger("management")
_task: asyncio.Task | None = None


async def _evaluator_loop() -> None:
    """Score new turns in the background, only while the company clock is running:
    judges cost money, and starting the API must never spend any."""
    from app.management import evaluators, mconfig
    from app.runtime import scheduler

    while True:
        interval = mconfig.eval_interval_seconds()
        await asyncio.sleep(max(15, interval or 60))
        if not interval or not scheduler.state.get("running"):
            continue
        try:
            from app.management import judgements

            if await asyncio.to_thread(judgements.sweep_drafts):
                log.info("draft decisions scored")
        except Exception:
            log.exception("draft decision sweep failed")
        try:
            result = await evaluators.run_evaluators(limit=mconfig.eval_batch(), since_hours=6)
            if result["turns_examined"]:
                log.info("evaluators scored %d turns", result["turns_examined"])
        except Exception:
            log.exception("background evaluator run failed")


def startup() -> None:
    global _task
    from app.core.config import settings
    from app.management import seed

    seed.startup_seed()
    if not settings.mock_world:
        _task = asyncio.get_running_loop().create_task(_evaluator_loop())


def shutdown() -> None:
    if _task:
        _task.cancel()
