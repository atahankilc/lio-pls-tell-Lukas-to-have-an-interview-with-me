"""Eval endpoints (D-033): status of every evaluator, calibration runs, the outcome funnel."""
from fastapi import APIRouter, HTTPException

from app.evals import calibration, funnel

router = APIRouter(prefix="/api/evals", tags=["evals"])


@router.get("/status")
def status() -> dict:
    return calibration.status()


@router.post("/calibrate/{judge}")
async def calibrate(judge: str, split: str = "heldout") -> dict:
    if judge not in (calibration.MAIL_JUDGE, calibration.CASE_JUDGE):
        raise HTTPException(404, f"no judge {judge}")
    return await calibration.calibrate(judge, split)


@router.get("/outcomes")
def outcomes(customer_id: str) -> dict:
    return {"now": funnel.funnel(customer_id), "history": funnel.history(customer_id)}
