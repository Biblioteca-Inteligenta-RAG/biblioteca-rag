import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Query

from src.backend import config
from src.backend.errors import AppError
from src.backend.mappers import to_public
from src.backend.storage import write_text_atomic
from src.core.api_schemas import DocumentDeleteResponse, DocumentListResponse
from src.core.schemas import DocumentFormat, IndexingStatus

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


@router.post("/documents/{document_id}/reindex")
def reindex_document(document_id: str):
    start = time.perf_counter()
    meta_file = _find_meta_file(document_id)
    metadata = json.loads(meta_file.read_text(encoding="utf-8"))

    # TODO: aici se va apela modulul colegilor (ING/RET) care reindexează documentul
    metadata["reindexed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    write_text_atomic(meta_file, json.dumps(metadata, ensure_ascii=False))

    return {
        "document_id": document_id,
        "status": "reindexed",
        "took_ms": round((time.perf_counter() - start) * 1000, 1),
    }