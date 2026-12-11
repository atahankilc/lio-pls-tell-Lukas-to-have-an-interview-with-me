"""HTTP routes of the workspace module."""
import asyncio

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.tools import ToolError
from app.workspace import coverage, files, onboarding, sync, tables, watch

router = APIRouter(tags=["workspace"])
P = "/api/workspace"


def _customer(customer_id: str):
    try:
        return files.get_customer(customer_id)
    except ToolError as e:
        raise HTTPException(404, str(e)) from e


@router.post(P + "/{customer_id}/sync")
async def sync_now(customer_id: str, force: bool = False):
    """Fetch what changed on the customer's portal (or rescan its folder) and report it."""
    _customer(customer_id)
    try:
        result = await sync.sync_customer(customer_id, force=force)
    except ToolError as e:
        raise HTTPException(502, str(e)) from e
    if result.fresh:
        watch.notify(result)
    return result.as_dict()


@router.get(P + "/{customer_id}/files")
async def list_files(customer_id: str, folder: str = "", pattern: str = ""):
    customer = _customer(customer_id)
    await asyncio.to_thread(files.scan, customer)
    rows = {f.path: f for f in files.known_files(customer_id)}
    paths = files.filter_paths(list(rows), folder, pattern)
    return {"count": len(paths), "files": [
        {"path": p, "bytes": rows[p].bytes, "sha256": rows[p].sha256,
         "first_seen": rows[p].first_seen.isoformat(), "last_changed": rows[p].last_changed.isoformat()}
        for p in paths]}


@router.get(P + "/{customer_id}/tables")
async def list_tables(customer_id: str):
    customer = _customer(customer_id)
    infos = await asyncio.to_thread(tables.list_tables, customer)
    return [{"name": t.name, "source": t.source, "sheet": t.sheet, "rows": t.rows,
             "columns": [{"name": c["name"], "type": c["type"]} for c in t.columns]} for t in infos]


@router.get(P + "/{customer_id}/coverage")
async def get_coverage(customer_id: str):
    """How much of the customer's data agents have read or loaded, what is new since, and
    how much knowledge they wrote down about this customer."""
    customer = _customer(customer_id)
    return await asyncio.to_thread(coverage.coverage, customer)


class SourceIn(BaseModel):
    kind: str = Field(description="folder | portal")
    path: str | None = Field(default=None, description="folder: where the files are; portal: where to keep them")
    url: str | None = None
    token_env: str | None = Field(default=None, description="Name of the .env variable holding the portal token")


class CustomerIn(BaseModel):
    id: str
    name: str
    source: SourceIn


@router.post("/api/customers", status_code=201)
async def add_customer(body: CustomerIn):
    """Onboard a customer: register it, fetch or index its files, ask the CEO to staff it."""
    try:
        return await onboarding.onboard(body.id, body.name, body.source.model_dump(exclude_none=True))
    except onboarding.OnboardingError as e:
        raise HTTPException(409 if "already exists" in str(e) else 400, str(e)) from e
