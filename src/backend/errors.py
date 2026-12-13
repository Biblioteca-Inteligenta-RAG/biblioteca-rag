"""Erorile au mereu aceeași formă, ca frontend-ul să le afișeze simplu:

{"error": {"code": "empty_query", "message": "Textul căutat lipsește."}}
"""


class AppError(Exception):
    """Eroarea noastră: cod HTTP, cod scurt și mesaj."""

    def __init__(self, status_code: int, code: str, message: str):
        self.status_code = status_code
        self.code = code
        self.message = message


def error_body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}