import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, File, UploadFile
from fastapi.concurrency import run_in_threadpool

from src.backend import config, services, telemetry
from src.backend.errors import AppError
from src.backend.storage import write_bytes_atomic, write_text_atomic

router = APIRouter()

@router.post("/documents/upload", status_code=201)
async def upload(file: UploadFile = File(...)):
    start = time.perf_counter()

    extension = Path(file.filename or "").suffix.lower()
    if extension not in config.ALLOWED_EXTENSIONS:
               raise AppError(
            415,
            "INVALID_FILE_FORMAT",
            "Sunt permise doar fișiere .pdf, .txt și .md.",
            {"allowed_formats": ["pdf", "txt", "md"]},
        )

    # Citim cel mult limita + 1 byte, ca să nu încărcăm în memorie un fișier uriaș
    content = await file.read(config.MAX_UPLOAD_BYTES + 1)
    if len(content) == 0:
                raise AppError(400, "CORRUPT_OR_EMPTY_FILE", "Fișierul este gol.")
    if len(content) > config.MAX_UPLOAD_BYTES:
            raise AppError(413, "FILE_TOO_LARGE", "Fișierul depășește limita de 20 MB.")

    # Nume sigur: nu folosim niciodată numele trimis de utilizator pe disc
    document_id = "doc_" + uuid.uuid4().hex[:8]
    stored_as = f"{document_id}{extension}"
    document_path = config.UPLOAD_DIR / stored_as
    write_bytes_atomic(document_path, content)

    metadata = {
        "document_id": document_id,
        "filename": file.filename,
        "format": extension.lstrip("."),
        "size_bytes": len(content),
        "stored_as": stored_as,
        "status": "received",
        "uploaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }

    # Procesarea (extragere, chunking, indexare) o fac colegii; o rulăm într-un fir separat,
    # ca un document greu să nu blocheze celelalte cereri.
    try:
        with telemetry.stage("ingest"):
            info = await run_in_threadpool(services.ingest_document, document_path)
    except Exception:
        document_path.unlink(missing_ok=True)
        raise AppError(
            400,
            "CORRUPT_OR_EMPTY_FILE",
            "Documentul nu a putut fi procesat (fișier corupt sau ilizibil).",
        )

    if info:
        metadata.update(info)
        metadata["status"] = "indexed"

    write_text_atomic(
        config.UPLOAD_DIR / f"{document_id}.json", json.dumps(metadata, ensure_ascii=False)
    )

    visible = {k: v for k, v in metadata.items() if k not in ("stored_as", "uploaded_at")}
    elapsed_ms = (time.perf_counter() - start) * 1000
    telemetry.record_ingest(len(content), elapsed_ms)
    return {**visible, "took_ms": round(elapsed_ms, 1)}