import time

from fastapi import APIRouter
from pydantic import BaseModel

from src.backend import services, telemetry
from src.backend.errors import AppError

router = APIRouter()


class SearchRequest(BaseModel):
    query: str
    top_k: int = 5


@router.post("/search")
def search(body: SearchRequest):
    if not body.query.strip():
               raise AppError(422, "VALIDATION_ERROR", "Interogarea nu poate fi goală.")

    start = time.perf_counter()
    with telemetry.stage("search"):
        results = services.search_chunks(body.query, body.top_k)
    took_ms = round((time.perf_counter() - start) * 1000, 1)

    return {"query": body.query, "results": results, "took_ms": took_ms}