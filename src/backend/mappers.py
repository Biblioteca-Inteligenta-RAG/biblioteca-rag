"""Transformă datele noastre interne în forma din contractul API (src/core/api_schemas.py)."""
from pathlib import Path

from src.core.api_schemas import DocumentPublicDTO

# Stările din fișele noastre -> stările din contract (IndexingStatus)
_STATUS_MAP = {"received": "pending", "indexed": "indexed"}


def to_public(meta: dict) -> DocumentPublicDTO | None:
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
