from pathlib import Path

ALLOWED_EXTENSIONS = {".pdf", ".txt", ".md"}
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB (recomandarea din contract)
UPLOAD_DIR = Path("data/uploads")

INDEX_DIR = Path("data/index")  # unde va sta indexul (de confirmat cu RET)
