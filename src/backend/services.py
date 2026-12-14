"""Punctul de legătură cu modulele colegilor.

Acum funcțiile întorc date de test (mock). Când un coleg îți dă funcția reală,
o apelezi aici în locul datelor de test. Rutele nu se schimbă.
"""
from pathlib import Path

from src.core.api_schemas import QARequest, SearchHitDTO, SearchRequest
from src.core.schemas import AccessContext, AccessLevel, Citation, QAResponse, TelemetryMetrics


def search_chunks(request: SearchRequest) -> list[SearchHitDTO]:
    # TODO: RET-1 (căutare pe cuvinte) și RET-2 (căutare semantică).
    # `request` are: query, top_k, mode, document_ids, collection, tags, min_score.
    # Funcția întoarce o listă de SearchHitDTO, ordonată după relevanță (rank 1, 2, ...).
    return []


def answer_question(request: QARequest) -> QAResponse:
    # TODO: AI-1 (context și prag de relevanță) și AI-2 (model și citări).
    # `request` are: question, top_k, retrieval_mode, synthesis_mode, relevance_threshold,
    # document_ids, collection, tags. Funcția întoarce un QAResponse (src/core/schemas.py);
    # dacă nu găsește nimic peste prag, întoarce answered=False cu refusal_reason.
    return QAResponse(
        question=request.question,
        answer="Acesta este un răspuns de test.",
        answered=True,
        citations=[
            Citation(
                document_id="doc_00000000",
                filename="exemplu.txt",
                chunk_id="chunk_00000000_0",
                page_number=1,
                excerpt="Fragment de test.",
                relevance_score=0.5,
                citation_label="[exemplu.txt, p. 1]",
            )
        ],
        confidence_score=0.5,
        synthesis_mode=request.synthesis_mode,
        retrieval_mode=request.retrieval_mode,
        telemetry=TelemetryMetrics(total_ms=0.0),
    )


def resolve_access(token: str | None) -> AccessContext:
    # TODO: TL (securitate): verifică tokenul și întoarce contextul real.
    # Până atunci, orice cerere primește stratul PUBLIC (cum cere contractul).
    return AccessContext(
        actor_id="anonymous",
        role="guest",
        max_access_level=AccessLevel.PUBLIC,
        can_upload=True,
        can_delete=True,
    )


def ingest_document(file_path: Path) -> dict | None:
    # TODO: ING-1 (PDF), ING-2 (TXT/MD), apoi RET-1/RET-2 pentru indexare.
    # Când e gata, întoarce de ex.: {"pages": 24, "chunks": 61}
    # Dacă fișierul e corupt, funcția aruncă o eroare.
    return None
