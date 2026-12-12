"""Detection endpoints: map tables, run detectors, see mappings and findings."""
from fastapi import APIRouter
from sqlalchemy import func, select

from app.core.db import session
from app.detect import detectors, mapping
from app.detect.models import DetectorFinding

router = APIRouter(prefix="/api/detect", tags=["detect"])


@router.post("/{customer_id}/map")
async def run_mapping(customer_id: str, force: bool = False) -> dict:
    return await mapping.refresh(customer_id, force=force)


@router.post("/{customer_id}/run")
async def run_detectors(customer_id: str) -> dict:
    return await detectors.run(customer_id)


@router.get("/{customer_id}/status")
def status(customer_id: str) -> dict:
    maps = mapping.status(customer_id)
    with session() as s:
        last = s.scalar(select(func.max(DetectorFinding.run_id)).where(DetectorFinding.customer_id == customer_id))
        rows = s.execute(select(DetectorFinding.detector, DetectorFinding.outcome, func.count())
                         .where(DetectorFinding.customer_id == customer_id, DetectorFinding.run_id == last)
                         .group_by(DetectorFinding.detector, DetectorFinding.outcome)).all() if last else []
    return {
        "mappings": {k: {"status": m.status, "sources": m.sources, "checks": m.checks, "notes": m.notes,
                         "mapped_at": m.mapped_at.isoformat()} for k, m in maps.items()},
        "last_run": last,
        "findings": [{"detector": d, "outcome": o, "count": n} for d, o, n in rows],
    }
