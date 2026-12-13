from fastapi import APIRouter

from src.backend import telemetry

router = APIRouter()


@router.get("/metrics")
def metrics():
    return telemetry.snapshot()