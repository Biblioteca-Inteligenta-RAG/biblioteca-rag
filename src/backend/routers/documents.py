import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Query

from src.backend import config, services, telemetry
from src.backend.errors import AppError
from src.backend.mappers import to_public
from src.backend.storage import write_text_atomic
from src.core.api_schemas import (
    DocumentDeleteResponse,
    DocumentListResponse,
    DocumentPublicDTO,
    DocumentReindexRequest,
    DocumentUploadResponse,
)
from src.core.schemas import DocumentFormat, IndexingStatus, TelemetryMetrics

router = APIRouter()


def _read_all():
    documents = []
    if config.UPLOAD_DIR.exists():
        for meta_file in config.UPLOAD_DIR.glob("doc_*.json"):
            try:
                data = json.loads(meta_file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue  # o fișă stricată nu trebuie să blocheze lista
            if isinstance(data, dict) and "document_id" in data:
                documents.append(data)
    return sorted(documents, key=lambda d: d.get("uploaded_at", ""))


def _find_meta_file(document_id: str):
    """Întoarce calea fișei documentului sau aruncă 404."""
    # Acceptăm doar forma exactă doc_ + 8 caractere, ca nimeni să nu poată accesa alte fișiere
    meta_file = config.UPLOAD_DIR / f"{document_id}.json"
    if not re.fullmatch(r"doc_[0-9a-f]{8}", document_id) or not meta_file.exists():
        raise AppError(404, "DOCUMENT_NOT_FOUND", "Documentul nu există.")
    return meta_file


@router.get("/documents", response_model=DocumentListResponse)
def list_documents(
    status: IndexingStatus | None = None,
    file_format: DocumentFormat | None = None,
    collection: str | None = None,
    tag: str | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    documents = [d for d in map(to_public, _read_all()) if d is not None]

    # Filtre opționale din contract
    if status:
        documents = [d for d in documents if d.status == status]
    if file_format:
        documents = [d for d in documents if d.file_format == file_format]
    if collection:
        documents = [d for d in documents if d.collection == collection]
    if tag:
        documents = [d for d in documents if tag in d.tags]

    return DocumentListResponse(
        items=documents[offset : offset + limit],
        total=len(documents),
        limit=limit,
        offset=offset,
    )


@router.delete("/documents/{document_id}", response_model=DocumentDeleteResponse)
def delete_document(document_id: str):
    meta_file = _find_meta_file(document_id)
    try:
        stored_as = json.loads(meta_file.read_text(encoding="utf-8")).get("stored_as")
    except (OSError, ValueError, AttributeError):
        stored_as = None  # fișă stricată: ștergem măcar fișa
    if stored_as:
        (config.UPLOAD_DIR / Path(stored_as).name).unlink(missing_ok=True)
    meta_file.unlink()
    return DocumentDeleteResponse(document_id=document_id)


@router.get("/documents/{document_id}", response_model=DocumentPublicDTO)
def get_document(document_id: str):
    meta_file = _find_meta_file(document_id)
    try:
        metadata = json.loads(meta_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        metadata = None
    document = to_public(metadata) if isinstance(metadata, dict) else None
    if document is None:
        raise AppError(500, "INTERNAL_ERROR", "Fișa documentului este stricată.")
    return document


@router.post("/documents/{document_id}/reindex", response_model=DocumentUploadResponse)
def reindex_document(document_id: str, body: DocumentReindexRequest | None = None):
    start = time.perf_counter()
    meta_file = _find_meta_file(document_id)
    try:
        metadata = json.loads(meta_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise AppError(500, "INTERNAL_ERROR", "Fișa documentului este stricată.")

    # Dacă nu trimite corp, folosim valorile implicite din contract
    settings = body or DocumentReindexRequest()

    # Reindexarea o fac colegii (ING/RET); aici doar o apelăm, ca la upload.
    ingest_start = time.perf_counter()
    stored_as = metadata.get("stored_as")
    if stored_as:
        try:
            info = services.ingest_document(config.UPLOAD_DIR / Path(stored_as).name)
        except Exception:
            raise AppError(
                400,
                "CORRUPT_OR_EMPTY_FILE",
                "Documentul nu a putut fi procesat (fișier corupt sau ilizibil).",
            )
        if info:
            metadata.update(info)
            metadata["status"] = "indexed"
    ingestion_ms = (time.perf_counter() - ingest_start) * 1000

    metadata["chunk_size"] = settings.chunk_size
    metadata["chunk_overlap"] = settings.chunk_overlap
    metadata["reindexed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    write_text_atomic(meta_file, json.dumps(metadata, ensure_ascii=False))

    document = to_public(metadata)
    if document is None:
        raise AppError(500, "INTERNAL_ERROR", "Fișa documentului este stricată.")
    return DocumentUploadResponse(
        document=document,
        telemetry=TelemetryMetrics(
            ingestion_ms=round(ingestion_ms, 1),
            total_ms=round((time.perf_counter() - start) * 1000, 1),
            **telemetry.resources(),
        ),
    )
