"""Agent runtime: registry, messaging, memory, LLM layer, agent loop, scheduler.

Public interface for other modules (stable signatures, see docs/architecture.md):

    from app.runtime import registry, messaging, llm, memory
    from app.runtime.agent import run_turn
"""
from app.runtime import (  # noqa: F401
    llm,
    memory,
    messaging,
    models,
    registry,
    scheduler,
    tools_builtin,
)
from app.runtime.api import router  # noqa: F401


def startup() -> None:
    """Seed the registries (case types, autonomy tiers), staff every customer with an account lead, start the clock."""
    import logging

    from app.core.config import settings
    from app.runtime import cases, roles
    log = logging.getLogger("runtime")
    n, m = cases.seed_registry(), cases.seed_policies()
    if n or m:
        log.info("seeded %d case types and %d autonomy policies", n, m)
    if not settings.mock_world:
        roles.ensure_account_leads()
        roles.sync_account_leads()
        roles.sync_case_owners()
    scheduler.startup()
    if not settings.mock_world:
        from app.runtime import recheck
        try:
            woken = recheck.wake_stopped()
            if woken:
                log.info("checker changed: woke owners of cases %s", woken)
        except Exception:
            log.exception("recheck after checker change failed")
        import asyncio

        from app.runtime import decisions
        try:
            asyncio.get_running_loop().create_task(decisions.batch_loop())
        except RuntimeError:
            pass
        from app.runtime import learning
        if learning.AUTO:
            try:
                asyncio.get_running_loop().create_task(learning.loop())  # D-064
            except RuntimeError:
                pass


shutdown = scheduler.shutdown
