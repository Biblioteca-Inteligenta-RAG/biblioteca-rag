import time

from fastapi import APIRouter

from src.backend import services, telemetry
from src.core.api_schemas import SearchRequest, SearchResponseDTO
from src.core.schemas import TelemetryMetrics

router = APIRouter()


@router.post("/search", response_model=SearchResponseDTO)
def search(body: SearchRequest):
    # Validarea (interogare goală, top_k între 1 și 20, mode valid) o face deja SearchRequest.
    start = time.perf_counter()
    with telemetry.stage("search"):
        results = services.search_chunks(body)
    retrieval_ms = (time.perf_counter() - start) * 1000

    return SearchResponseDTO(
        query=body.query,
        mode=body.mode,
        results=results,
        telemetry=TelemetryMetrics(
            retrieval_ms=round(retrieval_ms, 1),
            total_ms=round(retrieval_ms, 1),
            **telemetry.resources(),
        ),
    )
