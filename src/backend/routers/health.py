from fastapi import APIRouter

from src.backend import telemetry
from src.backend.storage import read_all_documents
from src.core.api_schemas import HealthResponseDTO

router = APIRouter()


@router.get("/health", response_model=HealthResponseDTO)
def health():
    documents = read_all_documents()
    return HealthResponseDTO(
        status="ok",
        offline_mode=True,
        document_count=len(documents),
        chunk_count=sum(
            d.get("chunks", 0) for d in documents if isinstance(d.get("chunks", 0), int)
        ),
        **telemetry.health_numbers(),
    )
