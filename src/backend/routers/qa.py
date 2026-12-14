import time

from fastapi import APIRouter
from pydantic import BaseModel

from src.backend import services, telemetry
from src.backend.errors import AppError

router = APIRouter()


class AskRequest(BaseModel):
    question: str
    top_k: int = 5

@router.post("/qa/ask")
def ask(body: AskRequest):
    if not body.question.strip():
                raise AppError(422, "VALIDATION_ERROR", "Întrebarea nu poate fi goală.")

    start = time.perf_counter()
    with telemetry.stage("answer"):
        rezultat = services.answer_question(body.question, body.top_k)
    took_ms = round((time.perf_counter() - start) * 1000, 1)

    return {**rezultat, "took_ms": took_ms}