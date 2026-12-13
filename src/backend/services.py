"""Punctul de legătură cu modulele colegilor.

Acum funcțiile întorc date de test (mock). Când un coleg îți dă funcția reală,
o apelezi aici în locul datelor de test. Rutele nu se schimbă.
"""
from pathlib import Path

def search_chunks(query: str, top_k: int) -> list:
    # TODO: RET-1 (căutare pe cuvinte) și RET-2 (căutare semantică)
    return []


def answer_question(question: str, top_k: int) -> dict:
    # TODO: AI-1 (context și prag de relevanță) și AI-2 (model și citări)
    return {
        "answered": True,
        "answer": "Acesta este un răspuns de test.",
        "confidence": 0.5,
        "citations": [
            {"document": "exemplu.txt", "page": 1, "snippet": "Fragment de test."}
        ],
    }

def ingest_document(file_path: Path) -> dict | None:
    # TODO: ING-1 (PDF), ING-2 (TXT/MD), apoi RET-1/RET-2 pentru indexare.
    # Când e gata, întoarce de ex.: {"pages": 24, "chunks": 61}
    # Dacă fișierul e corupt, funcția aruncă o eroare.
    return None