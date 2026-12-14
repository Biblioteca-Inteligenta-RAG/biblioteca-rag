"""Scheme de date comune (Pydantic v2) pentru Biblioteca Inteligenta Offline RAG.

Responsabil: TL (#4 [TL-1]).

Acest modul defineste contractele de date partajate intre toate straturile sistemului:
- Stratul de securitate / izolare pe niveluri (AccessLevel, AccessContext)
- Stratul de ingestie (ParsedDocument, ExtractedSegment, ChunkingConfig, DocumentChunk)
- Stratul de stocare si regasire (StoredDocumentRecord, DocumentMetadata, SearchQuery, SearchResult)
- Stratul AI / QA si citari (Citation, QAResponse)
- Telemetrie si evaluare (TelemetryMetrics, SystemHealthMetrics, EvalQuestion)

Principiu de securitate (izolarea pe straturi):
- Datele interne de stocare (ex. `storage_path`, hash intern) exista DOAR in
  `StoredDocumentRecord` (Stratul 3 - Data Access) si NU apar in `DocumentMetadata`
  sau DTO-urile publice trimise catre Frontend.
- Fiecare document si fragment poarta un `access_level` ierarhic, verificat la fiecare
  granita intre straturi fata de `AccessContext`-ul apelantului.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum, IntEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# 1. Securitate si izolare pe straturi (Layered Access Control)
# ---------------------------------------------------------------------------


class AccessLevel(IntEnum):
    """Niveluri ierarhice de sensibilitate a datelor (straturi de acces).

    Un apelant cu `max_access_level = L` poate accesa exclusiv resurse cu
    `resource.access_level <= L`. Nivelurile superioare raman complet invizibile
    pentru straturile inferioare.
    """

    PUBLIC = 0        # Materiale deschise din biblioteca (implicit pentru MVP)
    INTERNAL = 1      # Documentatie interna / cursuri cu acces limitat
    CONFIDENTIAL = 2  # Date sensibile / documentatie tehnica restrictionata
    RESTRICTED = 3    # Nivel maxim de sensibilitate (acces strict controlat)

    @classmethod
    def from_name(cls, value: str | int | AccessLevel) -> AccessLevel:
        """Converteste flexibil un nume ('public', 'CONFIDENTIAL') sau int in AccessLevel."""
        if isinstance(value, cls):
            return value
        if isinstance(value, int):
            return cls(value)
        normalized = value.strip().upper()
        try:
            return cls[normalized]
        except KeyError as exc:
            valid = ", ".join(m.name for m in cls)
            raise ValueError(
                f"Nivel de acces invalid '{value}'. Valori permise: {valid}"
            ) from exc


class AccessContext(BaseModel):
    """Context imutabil de securitate propagat de la API catre straturile inferioare.

    IMPORTANT:
    - `AccessContext` este construit EXCLUSIV de stratul de backend/securitate
      (Stratul 1) din token/sesiune, niciodata direct din campuri nevalidate ale
      utilizatorului.
    - Este obligatoriu la toate apelurile catre Stratul 2 (QA) si Stratul 3
      (Storage / Retrieval).
    """

    model_config = ConfigDict(frozen=True)

    actor_id: str = Field(
        default="anonymous",
        min_length=1,
        max_length=128,
        description="Identificatorul utilizatorului sau sesiunii locale.",
    )
    role: str = Field(
        default="guest",
        min_length=1,
        max_length=64,
        description="Rolul asociat sesiunii (ex. guest, student, researcher, admin).",
    )
    max_access_level: AccessLevel = Field(
        default=AccessLevel.PUBLIC,
        description="Cel mai inalt strat de date pe care apelantul are voie sa il acceseze.",
    )
    allowed_collections: tuple[str, ...] | None = Field(
        default=None,
        description=(
            "Lista de colectii/domenii permise. `None` inseamna acces la toate "
            "colectiile din cadrul `max_access_level`."
        ),
    )
    can_upload: bool = Field(
        default=False,
        description="Indica daca apelantul are dreptul sa incarce/reindexeze documente.",
    )
    can_delete: bool = Field(
        default=False,
        description="Indica daca apelantul are dreptul sa stearga documente.",
    )

    def can_read(
        self,
        resource_level: AccessLevel,
        resource_collection: str | None = None,
    ) -> bool:
        """Verifica daca apelantul poate citi o resursa de la nivelul dat."""
        if resource_level > self.max_access_level:
            return False
        if self.allowed_collections is not None and resource_collection is not None:
            return resource_collection in self.allowed_collections
        if self.allowed_collections is not None and resource_collection is None:
            # Daca apelantul este limitat la colectii explicite, resursele fara
            # colectie sunt accesibile doar daca sunt PUBLIC.
            return resource_level == AccessLevel.PUBLIC
        return True

    def can_write_at_level(
        self,
        target_level: AccessLevel,
        target_collection: str | None = None,
    ) -> bool:
        """Verifica daca apelantul poate incarca/modifica un document la nivelul cerut.

        Previne escaladarea privilegiilor: un utilizator nu poate scrie resurse
        intr-un strat superior nivelului propriu.
        """
        if not self.can_upload:
            return False
        return self.can_read(target_level, target_collection)

    def can_delete_at_level(
        self,
        target_level: AccessLevel,
        target_collection: str | None = None,
    ) -> bool:
        """Verifica daca apelantul poate sterge un document de la nivelul dat."""
        if not self.can_delete:
            return False
        return self.can_read(target_level, target_collection)


# ---------------------------------------------------------------------------
# 2. Enumerari de domeniu
# ---------------------------------------------------------------------------


class DocumentFormat(str, Enum):
    """Formate de fisier suportate conform specificatiei (PDF §5.1)."""

    PDF = "pdf"
    TXT = "txt"
    MARKDOWN = "md"


class IndexingStatus(str, Enum):
    """Starea ciclului de viata al indexarii unui document."""

    PENDING = "pending"
    PROCESSING = "processing"
    INDEXED = "indexed"
    FAILED = "failed"


class RetrievalMode(str, Enum):
    """Strategia de regasire a fragmentelor (PDF §7, §8.4)."""

    LEXICAL = "lexical"    # SQLite FTS5 / BM25
    SEMANTIC = "semantic"  # Embeddings ONNX + index vectorial
    HYBRID = "hybrid"      # Combinare lexical + re-ranking / RRF semantic


class SynthesisMode(str, Enum):
    """Strategia de construire a raspunsului (PDF §6, §7, §13)."""

    EXTRACTIVE = "extractive"  # Rapid, extractie propozitii cheie + context
    GENERATIVE = "generative"  # Optional, LLM local cuantizat (llama.cpp)


# ---------------------------------------------------------------------------
# 3. Scheme pentru Ingestie, Parsare si Segmentare (ING-1, ING-2)
# ---------------------------------------------------------------------------


class ExtractedSegment(BaseModel):
    """Unitate bruta extrasa dintr-un document (o pagina PDF sau o sectiune MD/TXT)."""

    text: str = Field(..., description="Textul extras din pagina sau sectiune.")
    page_number: int | None = Field(
        default=None,
        ge=1,
        description="Numarul paginii (1-indexat, pentru PDF).",
    )
    section_title: str | None = Field(
        default=None,
        max_length=256,
        description="Titlul sectiunii / antetului (pentru Markdown / TXT).",
    )
    heading_level: int | None = Field(
        default=None,
        ge=1,
        le=6,
        description="Nivelul ierarhic al antetului Markdown (H1..H6).",
    )
    has_table: bool = Field(
        default=False,
        description="Indica prezenta tabelelor detectate in segment (PDF).",
    )
    extra: dict[str, Any] = Field(
        default_factory=dict,
        description="Metadate suplimentare specifice parserului.",
    )


class ParsedDocument(BaseModel):
    """Rezultatul parsarii unui fisier inainte de curatare si segmentare."""

    document_id: str = Field(default_factory=lambda: str(uuid4()))
    filename: str = Field(..., min_length=1, max_length=255)
    title: str = Field(..., min_length=1, max_length=255)
    author: str | None = Field(default=None, max_length=255)
    file_format: DocumentFormat
    page_count: int | None = Field(default=None, ge=0)
    segments: list[ExtractedSegment] = Field(default_factory=list)


class ChunkingConfig(BaseModel):
    """Parametri configurabili pentru algoritmul de segmentare (PDF §5.2)."""

    chunk_size: int = Field(
        default=512,
        ge=64,
        le=4096,
        description="Dimensiunea tinta a unui fragment (in caractere).",
    )
    chunk_overlap: int = Field(
        default=64,
        ge=0,
        le=1024,
        description="Suprapunerea dintre fragmente consecutive (in caractere).",
    )
    respect_sentence_boundaries: bool = Field(
        default=True,
        description="Evita trunchierea arbitrara in mijlocul frazelor.",
    )

    @model_validator(mode="after")
    def validate_overlap_smaller_than_size(self) -> ChunkingConfig:
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError(
                f"chunk_overlap ({self.chunk_overlap}) trebuie sa fie strict mai mic "
                f"decat chunk_size ({self.chunk_size})."
            )
        return self


class DocumentChunk(BaseModel):
    """Fragment standardizat produs de ING si consumat de RET / AI (PDF §8.3)."""

    chunk_id: str = Field(default_factory=lambda: str(uuid4()))
    document_id: str = Field(..., min_length=1)
    filename: str = Field(..., min_length=1, max_length=255)
    chunk_index: int = Field(..., ge=0)
    text: str = Field(..., min_length=1)
    page_number: int | None = Field(default=None, ge=1)
    section_title: str | None = Field(default=None, max_length=256)
    char_start: int | None = Field(default=None, ge=0)
    char_end: int | None = Field(default=None, ge=0)
    access_level: AccessLevel = Field(
        default=AccessLevel.PUBLIC,
        description="Stratul de sensibilitate mostenit de la documentul parinte.",
    )
    collection: str | None = Field(default=None, max_length=128)
    tags: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_char_offsets(self) -> DocumentChunk:
        if (
            self.char_start is not None
            and self.char_end is not None
            and self.char_end < self.char_start
        ):
            raise ValueError("char_end nu poate fi mai mic decat char_start.")
        return self

    def format_source_label(self) -> str:
        """Formateaza eticheta standard de citare, ex. '[manual.pdf, p. 4]'."""
        if self.page_number is not None:
            return f"[{self.filename}, p. {self.page_number}]"
        if self.section_title:
            return f"[{self.filename}, § {self.section_title}]"
        return f"[{self.filename}]"


# ---------------------------------------------------------------------------
# 4. Scheme pentru Documente si Separarea Straturilor de Stocare (RET-1)
# ---------------------------------------------------------------------------


class DocumentMetadata(BaseModel):
    """Metadate de domeniu pentru un document — FARA cai locale de disc sau date interne.

    Sigur de utilizat intre Stratul 2 (Servicii/QA) si Stratul 1 (API), dupa
    verificarea `AccessContext`.
    """

    document_id: str = Field(default_factory=lambda: str(uuid4()))
    filename: str = Field(..., min_length=1, max_length=255)
    title: str = Field(..., min_length=1, max_length=255)
    author: str | None = Field(default=None, max_length=255)
    file_format: DocumentFormat
    file_size_bytes: int = Field(..., ge=0)
    page_count: int | None = Field(default=None, ge=0)
    chunk_count: int = Field(default=0, ge=0)
    imported_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    status: IndexingStatus = Field(default=IndexingStatus.PENDING)
    error_message: str | None = Field(default=None, max_length=500)
    access_level: AccessLevel = Field(default=AccessLevel.PUBLIC)
    collection: str | None = Field(default=None, max_length=128)
    tags: list[str] = Field(default_factory=list)

    @field_validator("tags", mode="before")
    @classmethod
    def normalize_tags(cls, value: list[str] | None) -> list[str]:
        if not value:
            return []
        cleaned = [tag.strip().lower() for tag in value if tag and tag.strip()]
        # Pastreaza ordinea eliminand duplicatele
        return list(dict.fromkeys(cleaned))


class StoredDocumentRecord(DocumentMetadata):
    """Inregistrare interna pentru Stratul 3 (Data Access / Vault).

    ATENTIE — GRANITA DE SECURITATE:
    Contine calea fizica pe disc (`storage_path`) si hash-ul intern (`sha256`).
    Acest obiect NU trebuie niciodata serializat direct intr-un raspuns HTTP.
    Folositi `.to_domain_metadata()` la trecerea catre straturile superioare.
    """

    storage_path: str = Field(
        ...,
        min_length=1,
        description="Cale interna pe Raspberry Pi 4 (izolata in directorul data/).",
    )
    sha256: str = Field(
        ...,
        min_length=64,
        max_length=64,
        description="Amprenta SHA-256 a fisierului pentru integritate si deduplicare.",
    )

    def to_domain_metadata(self) -> DocumentMetadata:
        """Elimina campurile sensibile de stocare inainte de a urca in Stratul 2/1."""
        data = self.model_dump(exclude={"storage_path", "sha256"})
        return DocumentMetadata(**data)


# ---------------------------------------------------------------------------
# 5. Scheme pentru Cautare si Regasire (RET-1, RET-2)
# ---------------------------------------------------------------------------


class SearchQuery(BaseModel):
    """Cerere de cautare trimisa catre motorul de regasire (Stratul 3)."""

    query_text: str = Field(..., min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=50)
    mode: RetrievalMode = Field(default=RetrievalMode.HYBRID)
    document_ids: list[str] | None = Field(
        default=None,
        description="Filtrare optionala pe o submultime de documente.",
    )
    collection: str | None = Field(default=None, max_length=128)
    tags: list[str] | None = Field(default=None)
    min_score: float = Field(default=0.0, ge=0.0, le=1.0)

    @field_validator("query_text")
    @classmethod
    def strip_query(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("Interogarea nu poate fi goala.")
        return stripped


class SearchResult(BaseModel):
    """Rezultat ordonat al regasirii semantice, lexicale sau hibride."""

    chunk: DocumentChunk
    score: float = Field(..., ge=0.0, description="Scorul final agregat de relevanta.")
    lexical_score: float | None = Field(default=None, ge=0.0)
    semantic_score: float | None = Field(default=None, ge=-1.0, le=1.0)
    rank: int = Field(..., ge=1, description="Pozitia in clasament (1-indexata).")


# ---------------------------------------------------------------------------
# 6. Scheme pentru QA, Citari Verificabile si Telemetrie (AI-1, AI-2, BE, QA)
# ---------------------------------------------------------------------------


class TelemetryMetrics(BaseModel):
    """Metrici de executie per operatie (PDF §5.6, §14)."""

    ingestion_ms: float | None = Field(default=None, ge=0.0)
    embedding_ms: float | None = Field(default=None, ge=0.0)
    retrieval_ms: float | None = Field(default=None, ge=0.0)
    synthesis_ms: float | None = Field(default=None, ge=0.0)
    total_ms: float = Field(..., ge=0.0)
    ram_used_mb: float | None = Field(default=None, ge=0.0)
    ram_percent: float | None = Field(default=None, ge=0.0, le=100.0)
    cpu_percent: float | None = Field(default=None, ge=0.0, le=100.0)


class Citation(BaseModel):
    """Citare explicita si verificabila catre un fragment sursa (PDF §5.4, §8.5)."""

    document_id: str = Field(..., min_length=1)
    filename: str = Field(..., min_length=1, max_length=255)
    chunk_id: str = Field(..., min_length=1)
    page_number: int | None = Field(default=None, ge=1)
    section_title: str | None = Field(default=None, max_length=256)
    excerpt: str = Field(
        ...,
        min_length=1,
        description="Textul exact al fragmentului utilizat pentru fundamentarea raspunsului.",
    )
    relevance_score: float = Field(..., ge=0.0)
    citation_label: str = Field(
        ...,
        min_length=1,
        description="Format scurt de referinta, ex. '[manual.pdf, p. 12]'.",
    )
    access_level: AccessLevel = Field(
        default=AccessLevel.PUBLIC,
        description="Folosit de gardianul Stratului 2 pentru verificarea anti-scurgere.",
    )


class QAResponse(BaseModel):
    """Raspuns structurat al pipeline-ului de Question-Answering."""

    question: str = Field(..., min_length=1)
    answer: str = Field(..., min_length=1)
    answered: bool = Field(
        ...,
        description=(
            "`True` daca raspunsul este sustinut de fragmente peste pragul de relevanta; "
            "`False` daca informatia nu se regaseste in documentele accesibile."
        ),
    )
    refusal_reason: str | None = Field(
        default=None,
        description=(
            "Motiv standardizat de refuz anti-halucinatie. Nu divulga niciodata "
            "existenta documentelor dintr-un strat de acces superior."
        ),
    )
    citations: list[Citation] = Field(default_factory=list)
    confidence_score: float = Field(default=0.0, ge=0.0, le=1.0)
    synthesis_mode: SynthesisMode = Field(default=SynthesisMode.EXTRACTIVE)
    retrieval_mode: RetrievalMode = Field(default=RetrievalMode.HYBRID)
    telemetry: TelemetryMetrics

    @model_validator(mode="after")
    def validate_citations_when_answered(self) -> QAResponse:
        if self.answered and not self.citations:
            raise ValueError(
                "Un raspuns cu answered=True trebuie sa contina cel putin o citare verificabila."
            )
        return self


class SystemHealthMetrics(BaseModel):
    """Starea generala a sistemului si consumul hardware pe Raspberry Pi 4."""

    status: str = Field(default="ok")
    offline_mode: bool = Field(default=True)
    document_count: int = Field(default=0, ge=0)
    chunk_count: int = Field(default=0, ge=0)
    index_size_bytes: int = Field(default=0, ge=0)
    ram_used_mb: float = Field(default=0.0, ge=0.0)
    ram_total_mb: float = Field(default=0.0, ge=0.0)
    cpu_percent: float = Field(default=0.0, ge=0.0, le=100.0)
    uptime_seconds: float = Field(default=0.0, ge=0.0)


# ---------------------------------------------------------------------------
# 7. Scheme pentru Evaluare Experimentala (PM & QA — tests/eval_questions.json)
# ---------------------------------------------------------------------------


class EvalQuestion(BaseModel):
    """Intrebare adnotata din setul ground-truth (PDF §8.1, §14)."""

    id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=1)
    expected_document: str | None = Field(
        default=None,
        description="Numele fisierului sursa asteptat (`None` pentru intrebari capcana).",
    )
    expected_page: int | None = Field(default=None, ge=1)
    expected_section: str | None = Field(default=None)
    is_unanswerable: bool = Field(
        default=False,
        description="True pentru cele minimum 5 intrebari capcana fara acoperire.",
    )
    required_access_level: AccessLevel = Field(
        default=AccessLevel.PUBLIC,
        description="Nivelul minim de acces necesar pentru a putea raspunde.",
    )
