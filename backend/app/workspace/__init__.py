"""Customer workspace: files, tables and documents of a manufacturer we serve.

Tools: sync_workspace, list_files, changed_files, load_table, sql, describe_tables,
read_document, extract_fields. Routes under /api/workspace. Nothing in this
package knows a particular customer.
"""
import asyncio
import logging

from app.core.config import settings
from app.core.db import session
from app.core.models import Customer
from app.core.tools import ToolError
from app.workspace import coverage, files, models, onboarding, tools, watch  # noqa: F401
from app.workspace.api import router  # noqa: F401

log = logging.getLogger(__name__)

DATA_SUFFIX = "-data"


async def startup() -> None:
    """Configuration, not logic: every `<id>-data` folder in the data directory is a
    customer's workspace. Make sure each has its row, index its files, and start the
    background sync (it only works while the company clock runs)."""
    if settings.mock_world:
        return
    watch.start()
    n = await asyncio.to_thread(coverage.backfill_from_cache)
    if n:
        log.info("coverage: %d earlier document reads recorded as opens", n)
    if not settings.data_dir.is_dir():
        return
    for folder in sorted(settings.data_dir.iterdir()):
        if not folder.is_dir() or not folder.name.endswith(DATA_SUFFIX) or folder.name.startswith("."):
            continue
        customer_id = folder.name[: -len(DATA_SUFFIX)]
        if not customer_id:
            continue
        with session() as s:
            exists = s.get(Customer, customer_id) is not None
        if not exists:
            files.add_customer(customer_id, customer_id.replace("-", " ").replace("_", " ").title(), folder)
            log.info("customer %s created from %s", customer_id, folder)
    moved = await asyncio.to_thread(onboarding.migrate_sources)
    if moved:
        log.info("customer sources recorded on the row: %s", ", ".join(moved))
    with session() as s:
        customers = list(s.query(Customer))
    for c in customers:
        try:
            diff = await asyncio.to_thread(files.scan, c)
            log.info("workspace %s indexed: %s", c.id, diff.counts)
        except (ToolError, OSError) as e:  # a missing folder must not stop the app
            log.warning("workspace %s not indexed: %s", c.id, e)


def shutdown() -> None:
    watch.stop()
