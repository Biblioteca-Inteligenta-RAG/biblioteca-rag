"""Contracte DTO HTTP/REST intre Backend (Stratul 1) si Frontend (Stratul 0).

Responsabil: TL (#5 [TL-2]).

Aceste scheme definesc exclusiv payload-urile care traverseaza granita HTTP/JSON
dintre serverul FastAPI (`src/backend/routes.py`) si interfata web (`src/frontend/`).

Garantii de securitate la granita Stratul 1 <-> Stratul 0:
- Niciun camp intern de stocare (`storage_path`, `sha256`, cai locale) nu exista in DTO-uri.
- DTO-urile de citare si documente expun nivelul de acces ca eticheta lizibila (`PUBLIC`,
  `INTERNAL`, etc.), dar contin DOAR resurse deja autorizate pentru `AccessContext`.
- Erorile folosesc un format uniform (`APIErrorResponse`) fara stack traces sau detalii interne.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

from src.core.schemas import (
    AccessContext,
    AccessLevel,
    Citation,
    DocumentFormat,
    DocumentMetadata,
    IndexingStatus,
    QAResponse,
    RetrievalMode,
    SearchResult,
    SynthesisMode,
    SystemHealthMetrics,
    TelemetryMetrics,
)


# ---------------------------------------------------------------------------
# 1. Raspuns uniform de eroare (API Error Envelope)
# ---------------------------------------------------------------------------


class APIErrorResponse(BaseModel):
    """Format standardizat pentru toate erorile 4xx/5xx returnate de Backend."""

    error_code: str = Field(
        ...,
        examples=["INVALID_FILE_FORMAT", "DOCUMENT_NOT_FOUND", "ACCESS_DENIED"],
    )
    message: str = Field(..., description="Mesaj clar, afisabil in UI (fara stack trace).")
    details: dict[str, Any] | None = Field(
        default=None,
        description="Detalii optionale ne-sensibile (ex. campuri invalide).",
    )
    request_id: str | None = Field(default=None)


# ---------------------------------------------------------------------------
# 2. Contextul de acces al sesiunii curente (GET /api/v1/access/me)
# ---------------------------------------------------------------------------


class AccessProfileDTO(BaseModel):
    """Descrierea stratului de acces activ al sesiunii curente (pentru UI)."""

    actor_id: str
    role: str
    max_access_level: str = Field(
        ...,
        description="Numele stratului maxim accesibil (ex. 'PUBLIC', 'INTERNAL').",
    )
    max_access_rank: int = Field(..., ge=0, le=3)
    allowed_collections: list[str] | None = None
    can_upload: bool
    can_delete: bool

    @classmethod
    def from_context(cls, ctx: AccessContext) -> AccessProfileDTO:
        return cls(
            actor_id=ctx.actor_id,
            role=ctx.role,
            max_access_level=ctx.max_access_level.name,
            max_access_rank=int(ctx.max_access_level),
            allowed_collections=(
                list(ctx.allowed_collections)
                if ctx.allowed_collections is not None
                else None
            ),
            can_upload=ctx.can_upload,
            can_delete=ctx.can_delete,
        )


# ---------------------------------------------------------------------------
# 3. Gestiune Documente (Upload, Listare, Detalii, Reindexare, Stergere)
# ---------------------------------------------------------------------------


class DocumentPublicDTO(BaseModel):
    """Reprezentare publica/sanitizata a unui document pentru Frontend."""

    document_id: str
    filename: str
    title: str
    author: str | None = None
    file_format: DocumentFormat
    file_size_bytes: int
    page_count: int | None = None
    chunk_count: int
    imported_at: datetime
    status: IndexingStatus
    error_message: str | None = None
    access_level: str = Field(
        ...,
        description="Stratul de sensibilitate ('PUBLIC', 'INTERNAL', 'CONFIDENTIAL', 'RESTRICTED').",
    )
    collection: str | None = None
    tags: list[str] = Field(default_factory=list)

    @classmethod
    def from_metadata(cls, meta: DocumentMetadata) -> DocumentPublicDTO:
        return cls(
            document_id=meta.document_id,
            filename=meta.filename,
            title=meta.title,
            author=meta.author,
            file_format=meta.file_format,
            file_size_bytes=meta.file_size_bytes,
            page_count=meta.page_count,
            chunk_count=meta.chunk_count,
            imported_at=meta.imported_at,
            status=meta.status,
            error_message=meta.error_message,
            access_level=meta.access_level.name,
            collection=meta.collection,
            tags=list(meta.tags),
        )


class DocumentUploadResponse(BaseModel):
    """Raspuns pentru POST /api/v1/documents/upload."""

    document: DocumentPublicDTO
    telemetry: TelemetryMetrics


class DocumentListResponse(BaseModel):
    """Raspuns paginat pentru GET /api/v1/documents."""

    items: list[DocumentPublicDTO]
    total: int = Field(..., ge=0)
    limit: int = Field(..., ge=1)
    offset: int = Field(..., ge=0)


class DocumentReindexRequest(BaseModel):
    """Payload optional pentru POST /api/v1/documents/{document_id}/reindex."""

    chunk_size: int = Field(default=512, ge=64, le=4096)
    chunk_overlap: int = Field(default=64, ge=0, le=1024)

    @model_validator(mode="after")
    def validate_overlap_smaller_than_size(self) -> DocumentReindexRequest:
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError(
                f"chunk_overlap ({self.chunk_overlap}) trebuie sa fie strict mai mic "
                f"decat chunk_size ({self.chunk_size})."
            )
        return self


class DocumentDeleteResponse(BaseModel):
    """Raspuns pentru DELETE /api/v1/documents/{document_id}."""

    document_id: str
    deleted: bool = True


# ---------------------------------------------------------------------------
# 4. Cautare si Question-Answering (POST /api/v1/search, POST /api/v1/qa/ask)
# ---------------------------------------------------------------------------


class SearchRequest(BaseModel):
    """Cerere de cautare directa de fragmente (POST /api/v1/search)."""

    query: str = Field(..., min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)
    mode: RetrievalMode = Field(default=RetrievalMode.HYBRID)
    document_ids: list[str] | None = None
    collection: str | None = Field(default=None, max_length=128)
    tags: list[str] | None = None
    min_score: float = Field(default=0.0, ge=0.0, le=1.0)

    @field_validator("query")
    @classmethod
    def validate_non_empty_query(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Interogarea de cautare nu poate fi goala.")
        return cleaned


class SearchHitDTO(BaseModel):
    """Un fragment regasit, sanitizat pentru afisarea in Frontend."""

    rank: int
    chunk_id: str
    document_id: str
    filename: str
    page_number: int | None = None
    section_title: str | None = None
    text: str
    score: float
    lexical_score: float | None = None
    semantic_score: float | None = None
    citation_label: str
    access_level: str

    @classmethod
    def from_search_result(cls, result: SearchResult) -> SearchHitDTO:
        chunk = result.chunk
        return cls(
            rank=result.rank,
            chunk_id=chunk.chunk_id,
            document_id=chunk.document_id,
            filename=chunk.filename,
            page_number=chunk.page_number,
            section_title=chunk.section_title,
            text=chunk.text,
            score=result.score,
            lexical_score=result.lexical_score,
            semantic_score=result.semantic_score,
            citation_label=chunk.format_source_label(),
            access_level=chunk.access_level.name,
        )


class SearchResponseDTO(BaseModel):
    """Raspuns pentru POST /api/v1/search."""

    query: str
    mode: RetrievalMode
    results: list[SearchHitDTO]
    telemetry: TelemetryMetrics


class QARequest(BaseModel):
    """Cerere de intrebare in limbaj natural (POST /api/v1/qa/ask)."""

    question: str = Field(..., min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)
    retrieval_mode: RetrievalMode = Field(default=RetrievalMode.HYBRID)
    synthesis_mode: SynthesisMode = Field(default=SynthesisMode.EXTRACTIVE)
    relevance_threshold: float = Field(default=0.35, ge=0.0, le=1.0)
    document_ids: list[str] | None = None
    collection: str | None = Field(default=None, max_length=128)
    tags: list[str] | None = None

    @field_validator("question")
    @classmethod
    def validate_non_empty_question(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Intrebarea nu poate fi goala.")
        return cleaned


class CitationDTO(BaseModel):
    """Citare afisata in interfata web alaturi de raspuns."""

    document_id: str
    filename: str
    chunk_id: str
    page_number: int | None = None
    section_title: str | None = None
    excerpt: str
    relevance_score: float
    citation_label: str

    @classmethod
    def from_citation(cls, citation: Citation) -> CitationDTO:
        return cls(
            document_id=citation.document_id,
            filename=citation.filename,
            chunk_id=citation.chunk_id,
            page_number=citation.page_number,
            section_title=citation.section_title,
            excerpt=citation.excerpt,
            relevance_score=citation.relevance_score,
            citation_label=citation.citation_label,
        )


class QAResponseDTO(BaseModel):
    """Raspuns pentru POST /api/v1/qa/ask."""

    question: str
    answer: str
    answered: bool
    refusal_reason: str | None = None
    citations: list[CitationDTO]
    confidence_score: float
    synthesis_mode: SynthesisMode
    retrieval_mode: RetrievalMode
    telemetry: TelemetryMetrics

    @classmethod
    def from_qa_response(cls, response: QAResponse) -> QAResponseDTO:
        return cls(
            question=response.question,
            answer=response.answer,
            answered=response.answered,
            refusal_reason=response.refusal_reason,
            citations=[CitationDTO.from_citation(c) for c in response.citations],
            confidence_score=response.confidence_score,
            synthesis_mode=response.synthesis_mode,
            retrieval_mode=response.retrieval_mode,
            telemetry=response.telemetry,
        )


# ---------------------------------------------------------------------------
# 5. Sanatate & Telemetrie (GET /api/v1/health, GET /api/v1/telemetry/summary)
# ---------------------------------------------------------------------------


class HealthResponseDTO(SystemHealthMetrics):
    """Raspuns pentru GET /api/v1/health."""

    available_access_levels: list[str] = Field(
        default_factory=lambda: [level.name for level in AccessLevel]
    )


class TelemetrySummaryDTO(BaseModel):
    """Sumar al metricilor recente pentru panoul de monitorizare din UI."""

    recent_operations: int = Field(default=0, ge=0)
    avg_retrieval_ms: float | None = Field(default=None, ge=0.0)
    avg_synthesis_ms: float | None = Field(default=None, ge=0.0)
    p95_total_ms: float | None = Field(default=None, ge=0.0)
    current_ram_used_mb: float = Field(default=0.0, ge=0.0)
    current_cpu_percent: float = Field(default=0.0, ge=0.0, le=100.0)
