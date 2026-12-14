import time

from fastapi import APIRouter
from pydantic import BaseModel

from src.backend import services, telemetry
from src.backend.errors import AppError

router = APIRouter()


class AskRequest(BaseModel):
    question: str
    k: int = 5

@router.post("/ask")
def ask(body: AskRequest):
    if not body.question.strip():
        raise AppError(400, "empty_question", "Întrebarea nu poate fi goală.")

    start = time.perf_counter()
    with telemetry.stage("answer"):
        rezultat = services.answer_question(body.question, body.k)
    took_ms = round((time.perf_counter() - start) * 1000, 1)

    return {**rezultat, "took_ms": took_ms}