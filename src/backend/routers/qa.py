import time

from fastapi import APIRouter

from src.backend import services, telemetry
from src.core.api_schemas import QARequest, QAResponseDTO

router = APIRouter()


@router.post("/qa/ask", response_model=QAResponseDTO)
def ask(body: QARequest):
    # Validarea (întrebare goală, top_k între 1 și 20, moduri valide) o face deja QARequest.
    start = time.perf_counter()
    with telemetry.stage("answer"):
        raspuns = services.answer_question(body)
    total_ms = round((time.perf_counter() - start) * 1000, 1)

    # Colegii completează retrieval_ms/synthesis_ms; noi adăugăm timpul total și RAM/CPU.
    raspuns.telemetry = raspuns.telemetry.model_copy(
        update={"total_ms": total_ms, **telemetry.resources()}
    )
    return QAResponseDTO.from_qa_response(raspuns)
