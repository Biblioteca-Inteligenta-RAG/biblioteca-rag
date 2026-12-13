from pathlib import Path

ALLOWED_EXTENSIONS = {".pdf", ".txt", ".md"}
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB
UPLOAD_DIR = Path("data/uploads")

INDEX_DIR = Path("data/index")  # unde va sta indexul (de confirmat cu RET)