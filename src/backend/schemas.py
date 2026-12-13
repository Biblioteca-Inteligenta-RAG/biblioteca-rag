"""Forma datelor primite de server (ce trimite frontend-ul)."""
from pydantic import BaseModel


class SearchRequest(BaseModel):
    query: str
    top_k: int = 5


class QARequest(BaseModel):
    question: str
    top_k: int = 3