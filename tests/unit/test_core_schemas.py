"""Teste unitare pentru schemele core, izolarea pe straturi si DTO-urile API (TL-1 & TL-2)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from src.core import (
    AccessContext,
    AccessDeniedError,
    AccessGuard,
    AccessLevel,
    AccessProfileDTO,
    ChunkingConfig,
    Citation,
    DocumentChunk,
    DocumentFormat,
    DocumentMetadata,
    DocumentPublicDTO,
    DocumentReindexRequest,
    LayerViolationError,
    QAResponse,
    QAResponseDTO,
    ResourceNotFoundError,
    SearchHitDTO,
    SearchResult,
    StoredDocumentRecord,
    TelemetryMetrics,
)


def _sample_chunk(
    *,
    chunk_id: str = "chk-1",
    level: AccessLevel = AccessLevel.PUBLIC,
    collection: str | None = "apd",
    page_number: int | None = 3,
    section_title: str | None = None,
) -> DocumentChunk:
    return DocumentChunk(
        chunk_id=chunk_id,
        document_id="doc-1",
        filename="manual.pdf",
        chunk_index=0,
        text="Fragment de test despre Raspberry Pi 4.",
        page_number=page_number,
        section_title=section_title,
        access_level=level,
        collection=collection,
    )


def test_access_level_hierarchy_and_parsing() -> None:
    assert AccessLevel.PUBLIC < AccessLevel.INTERNAL < AccessLevel.CONFIDENTIAL < AccessLevel.RESTRICTED
    assert AccessLevel.from_name("confidential") == AccessLevel.CONFIDENTIAL
    assert AccessLevel.from_name(1) == AccessLevel.INTERNAL
    with pytest.raises(ValueError):
        AccessLevel.from_name("top_secret")


def test_access_context_enforces_layers_and_prevents_escalation() -> None:
    internal_user = AccessContext(
        actor_id="student-1",
        role="student",
        max_access_level=AccessLevel.INTERNAL,
        allowed_collections=("apd",),
        can_upload=True,
        can_delete=False,
    )

    assert internal_user.can_read(AccessLevel.PUBLIC, "apd")
    assert internal_user.can_read(AccessLevel.INTERNAL, "apd")
    assert not internal_user.can_read(AccessLevel.CONFIDENTIAL, "apd")
    assert not internal_user.can_read(AccessLevel.INTERNAL, "hr-intern")

    assert internal_user.can_write_at_level(AccessLevel.INTERNAL, "apd")
    assert not internal_user.can_write_at_level(AccessLevel.CONFIDENTIAL, "apd")
    assert not internal_user.can_delete_at_level(AccessLevel.PUBLIC, "apd")

    with pytest.raises(AccessDeniedError):
        AccessGuard.assert_can_upload(internal_user, AccessLevel.CONFIDENTIAL, "apd")


def test_access_guard_hides_existence_and_blocks_layer_violations() -> None:
    public_ctx = AccessContext(max_access_level=AccessLevel.PUBLIC)

    # Citirea unui document dintr-un strat superior returneaza ResourceNotFoundError (404)
    with pytest.raises(ResourceNotFoundError):
        AccessGuard.assert_can_read(public_ctx, AccessLevel.CONFIDENTIAL)

    public_res = SearchResult(chunk=_sample_chunk(chunk_id="c1", level=AccessLevel.PUBLIC), score=0.7, rank=1)
    secret_res = SearchResult(chunk=_sample_chunk(chunk_id="c2", level=AccessLevel.RESTRICTED), score=0.95, rank=2)

    filtered = AccessGuard.filter_search_results([secret_res, public_res], public_ctx)
    assert len(filtered) == 1
    assert filtered[0].chunk.chunk_id == "c1"
    assert filtered[0].rank == 1

    # Daca un fragment neautorizat scapa spre Stratul 2 (QA), gardianul blocheaza executia
    with pytest.raises(LayerViolationError):
        AccessGuard.assert_search_results_authorized([public_res, secret_res], public_ctx)

    bad_citation = Citation(
        document_id="doc-secret",
        filename="secret.pdf",
        chunk_id="c2",
        page_number=1,
        excerpt="Date confidentiale",
        relevance_score=0.95,
        citation_label="[secret.pdf, p. 1]",
        access_level=AccessLevel.CONFIDENTIAL,
    )
    with pytest.raises(LayerViolationError):
        AccessGuard.assert_citations_authorized([bad_citation], public_ctx)


def test_stored_record_strips_internal_fields_across_layers() -> None:
    stored = StoredDocumentRecord(
        document_id="doc-42",
        filename="curs.pdf",
        title="Curs APD",
        file_format=DocumentFormat.PDF,
        file_size_bytes=1024,
        access_level=AccessLevel.INTERNAL,
        tags=["  RAG ", "apd", "rag"],
        storage_path="/srv/biblioteca-rag/data/vault/doc-42.pdf",
        sha256="a" * 64,
    )

    domain_meta = stored.to_domain_metadata()
    assert isinstance(domain_meta, DocumentMetadata)
    assert domain_meta.tags == ["rag", "apd"]
    assert not hasattr(domain_meta, "storage_path")
    assert not hasattr(domain_meta, "sha256")

    public_dto = DocumentPublicDTO.from_metadata(domain_meta)
    dumped = public_dto.model_dump()
    assert dumped["access_level"] == "INTERNAL"
    assert "storage_path" not in dumped
    assert "sha256" not in dumped


def test_chunking_config_and_qa_response_validation() -> None:
    with pytest.raises(ValidationError):
        ChunkingConfig(chunk_size=256, chunk_overlap=256)

    with pytest.raises(ValidationError):
        DocumentReindexRequest(chunk_size=256, chunk_overlap=256)

    telemetry = TelemetryMetrics(retrieval_ms=35.0, synthesis_ms=12.0, total_ms=47.0)

    # Raspuns cu answered=True fara citari trebuie respins
    with pytest.raises(ValidationError):
        QAResponse(
            question="Ce este RAG?",
            answer="RAG inseamna Retrieval-Augmented Generation.",
            answered=True,
            citations=[],
            telemetry=telemetry,
        )

    chunk = _sample_chunk(page_number=None, section_title="Arhitectura")
    assert chunk.format_source_label() == "[manual.pdf, § Arhitectura]"

    citation = Citation(
        document_id=chunk.document_id,
        filename=chunk.filename,
        chunk_id=chunk.chunk_id,
        section_title=chunk.section_title,
        excerpt=chunk.text,
        relevance_score=0.88,
        citation_label=chunk.format_source_label(),
        access_level=chunk.access_level,
    )
    qa = QAResponse(
        question="Despre ce placa este vorba?",
        answer="Despre Raspberry Pi 4 [manual.pdf, § Arhitectura].",
        answered=True,
        citations=[citation],
        confidence_score=0.88,
        telemetry=telemetry,
    )
    dto = QAResponseDTO.from_qa_response(qa)
    assert dto.answered is True
    assert len(dto.citations) == 1
    assert dto.citations[0].citation_label == "[manual.pdf, § Arhitectura]"


def test_api_dto_conversions() -> None:
    ctx = AccessContext(
        actor_id="lead-1",
        role="admin",
        max_access_level=AccessLevel.RESTRICTED,
        can_upload=True,
        can_delete=True,
    )
    profile = AccessProfileDTO.from_context(ctx)
    assert profile.max_access_level == "RESTRICTED"
    assert profile.max_access_rank == 3

    hit = SearchHitDTO.from_search_result(
        SearchResult(chunk=_sample_chunk(page_number=7), score=0.91, lexical_score=0.8, semantic_score=0.95, rank=1)
    )
    assert hit.citation_label == "[manual.pdf, p. 7]"
    assert hit.access_level == "PUBLIC"
