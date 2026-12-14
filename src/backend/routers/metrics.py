from fastapi import APIRouter

from src.backend import telemetry
from src.core.api_schemas import TelemetrySummaryDTO

router = APIRouter()


@router.get("/metrics")
def metrics():
    return telemetry.snapshot()


@router.get("/telemetry/summary", response_model=TelemetrySummaryDTO)
def telemetry_summary():
    return TelemetrySummaryDTO(**telemetry.summary())
