"""The overseer (foundations §10 step 5, D-037): watches load, the funnel and the evals; staffs case owners per
supplier; changes agents only through the forced loop; never changes evaluators. See docs/architecture.md."""
import asyncio
import logging
import os

from app.overseer import tools  # noqa: F401  (registers the tools)
from app.overseer.api import router  # noqa: F401

log = logging.getLogger("overseer")


def startup() -> None:
    if os.environ.get("MOCK_WORLD") == "1" or os.environ.get("OVERSEER", "1") == "0":
        return
    from app.overseer import clock
    if clock.ensure_overseer():
        log.info("hired the overseer")
    try:
        asyncio.get_running_loop().create_task(clock.run())
    except RuntimeError:
        pass
