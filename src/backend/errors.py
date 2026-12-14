import uuid

from src.core.api_schemas import APIErrorResponse


class AppError(Exception):
    """Eroarea noastră: cod HTTP, cod scurt, mesaj și detalii opționale."""

    def __init__(self, status_code: int, code: str, message: str, details: dict | None = None):
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details

def error_body(code: str, message: str, details: dict | None = None) -> dict:
    return APIErrorResponse(
        error_code=code,
        message=message,
        details=details,
        request_id="req-" + uuid.uuid4().hex[:8],
    ).model_dump()
