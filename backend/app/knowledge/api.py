"""Knowledge endpoints: run ingestion now, coverage, search."""
from fastapi import APIRouter

from app.knowledge import ingest, tools

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


@router.post("/{customer_id}/ingest")
async def run_ingest(customer_id: str, limit: int | None = None, budget_usd: float | None = None) -> dict:
    return await ingest.ingest_customer(customer_id, limit=limit, budget=budget_usd)


@router.get("/{customer_id}/coverage")
def coverage(customer_id: str) -> dict:
    from app.knowledge.ingest import clerk
    return tools.coverage(customer_id) | {"clerk": clerk()}


@router.get("/{customer_id}/search")
def search(customer_id: str, q: str, doc_type: str | None = None) -> list[dict]:
    return tools.search(customer_id, q, doc_type)
