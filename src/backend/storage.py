import json
import os
import tempfile
from pathlib import Path

from src.backend import config


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """Scrie un fișier „dintr-o bucată": ori apare întreg, ori nu apare deloc."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def write_text_atomic(path: Path, text: str) -> None:
    write_bytes_atomic(path, text.encode("utf-8"))


def read_all_documents() -> list[dict]:
    """Citește toate fișele de documente (doc_*.json), sortate după data încărcării."""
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
