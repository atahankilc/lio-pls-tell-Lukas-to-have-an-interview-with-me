"""Detection layer (D-032; foundations §5): the common data model per customer, detectors that open
cases, and short-lived workers. See docs/architecture.md (Detectors and workers: step 3).
"""
import asyncio
import logging
import os

from app.detect import models, negotiation, workers  # noqa: F401  (tables; the spawn_workers and price_position tools)
from app.detect.api import router  # noqa: F401

log = logging.getLogger("detect")
DAILY_SECONDS = 24 * 3600
_task: asyncio.Task | None = None


async def after_ingest(customer_id: str) -> dict:
    """Called after an ingestion batch changed something: refresh the mapping, then run the detectors."""
    from app.detect import detectors, mapping
    out = {"mapping": await mapping.refresh(customer_id)}
    out["detectors"] = await detectors.run(customer_id)
    return out


async def _daily() -> None:
    from sqlalchemy import select

    from app.core.db import session
    from app.core.models import Customer
    from app.workspace import watch
    last: dict[str, float] = {}
    loop = asyncio.get_running_loop()
    while True:
        await asyncio.sleep(600)
        if not watch.clock_running():
            continue
        with session() as s:
            ids = [c.id for c in s.scalars(select(Customer))]
        from app.knowledge.ingest import pending
        for cid in ids:
            if pending(cid):
                continue  # intake has not caught up; detection runs when it has (see knowledge.ingest)
            if loop.time() - last.get(cid, -DAILY_SECONDS) >= DAILY_SECONDS:
                last[cid] = loop.time()
                try:
                    await after_ingest(cid)
                except Exception:
                    log.warning("daily detection failed for %s", cid, exc_info=True)


def startup() -> None:
    global _task
    from app.detect import detectors
    detectors.seed_detectors()
    if os.environ.get("DETECT_AUTO", "1") == "0" or os.environ.get("MOCK_WORLD") == "1":
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    if _task is None or _task.done():
        _task = loop.create_task(_daily())
