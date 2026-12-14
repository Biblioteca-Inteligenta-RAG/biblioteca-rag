import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Query

from src.backend import config
from src.backend.errors import AppError
from src.backend.storage import write_text_atomic
from src.core.api_schemas import DocumentListResponse, DocumentPublicDTO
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


# Stările din fișele noastre vechi -> stările din contract (IndexingStatus)
_STATUS_MAP = {"received": "pending", "indexed": "indexed"}


def _to_public(meta: dict) -> DocumentPublicDTO | None:
    """Transformă fișa documentului în forma din contract (DocumentPublicDTO).

    Dacă fișa e incompletă sau stricată, întoarce None: nu blocăm lista din cauza ei.
    """
    try:
        return DocumentPublicDTO(
            document_id=meta["document_id"],
            filename=meta["filename"],
            title=Path(meta["filename"]).stem or meta["filename"],
            file_format=meta["format"],
            file_size_bytes=meta["size_bytes"],
            page_count=meta.get("pages"),
            chunk_count=meta.get("chunks", 0),
            imported_at=meta["uploaded_at"],
            status=_STATUS_MAP.get(meta.get("status"), "pending"),
            access_level="PUBLIC",
        )
    except (KeyError, TypeError, ValueError):
        return None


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
    documents = [d for d in map(_to_public, _read_all()) if d is not None]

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


@router.delete("/documents/{document_id}")
def delete_document(document_id: str):
    meta_file = _find_meta_file(document_id)
    try:
        stored_as = json.loads(meta_file.read_text(encoding="utf-8")).get("stored_as")
    except (OSError, ValueError, AttributeError):
        stored_as = None  # fișă stricată: ștergem măcar fișa
    if stored_as:
        (config.UPLOAD_DIR / Path(stored_as).name).unlink(missing_ok=True)
    meta_file.unlink()
    return {"document_id": document_id, "status": "deleted"}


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