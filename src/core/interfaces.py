"""Interfete de baza (ABC) intre modulele Bibliotecii Inteligente Offline RAG.

Responsabil: TL (#4 [TL-1]).

Fiecare subechipa (ING, RET, AI, BE) implementeaza interfetele aferente propriului strat:
- Stratul 1 (BE): `BaseAccessPolicy`, `BaseTelemetryCollector`
- Stratul 2 (ING & AI): `BaseDocumentParser`, `BaseTextCleaner`, `BaseChunker`,
  `BaseLocalModel`, `BaseCitationBuilder`, `BaseQAPipeline`
- Stratul 3 (RET): `BaseDocumentStorage`, `BaseLexicalIndex`, `BaseEmbeddingModel`,
  `BaseVectorIndex`, `BaseHybridRetriever`

Regula de izolare pe straturi:
- Toate metodele de citire/cautare/QA primesc explicit `access_ctx: AccessContext`.
- Niciun modul din Stratul 1 sau Stratul 2 nu acceseaza direct SQLite, indexul vectorial
  sau fisierele brute din `data/` — accesul trece obligatoriu prin interfetele Stratului 3.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Sequence

from src.core.schemas import (
    AccessContext,
    AccessLevel,
    ChunkingConfig,
    Citation,
    DocumentChunk,
    DocumentFormat,
    DocumentMetadata,
    IndexingStatus,
    ParsedDocument,
    QAResponse,
    SearchQuery,
    SearchResult,
    StoredDocumentRecord,
    SynthesisMode,
    SystemHealthMetrics,
    TelemetryMetrics,
)


# ---------------------------------------------------------------------------
# Stratul 1 — Politica de Acces & Telemetrie (BE / TL / QA)
# ---------------------------------------------------------------------------


class BaseAccessPolicy(ABC):
    """Rezolva credentialele / tokenul local al cererii intr-un `AccessContext` imutabil."""

    @abstractmethod
    def resolve_context(self, access_token: str | None) -> AccessContext:
        """Returneaza `AccessContext` pentru tokenul furnizat.

        Daca `access_token` este `None`, returneaza contextul implicit minimal
        (`AccessLevel.PUBLIC`, read-only). Daca tokenul este invalid, ridica
        `AccessDeniedError`.
        """


class BaseTelemetryCollector(ABC):
    """Colecteaza metrici de sistem (RAM, CPU, spatiu index) pe Raspberry Pi 4."""

    @abstractmethod
    def snapshot_resources(self) -> tuple[float, float, float]:
        """Returneaza `(ram_used_mb, ram_percent, cpu_percent)`."""

    @abstractmethod
    def build_health_metrics(
        self,
        document_count: int,
        chunk_count: int,
        index_size_bytes: int,
    ) -> SystemHealthMetrics:
        """Construieste raportul curent de sanatate al serviciului."""


# ---------------------------------------------------------------------------
# Stratul 2A — Ingestie, Curatare si Segmentare (ING-1, ING-2)
# ---------------------------------------------------------------------------


class BaseDocumentParser(ABC):
    """Extrage textul si metadatele din fisiere PDF (ING-1) sau TXT/MD (ING-2)."""

    @property
    @abstractmethod
    def supported_formats(self) -> set[DocumentFormat]:
        """Formatele suportate de acest parser."""

    @abstractmethod
    def parse(
        self,
        file_path: Path,
        document_id: str,
        original_filename: str,
    ) -> ParsedDocument:
        """Parseaza fisierul si returneaza segmentele cu metadate de pagina/sectiune.

        Trebuie sa ridice `DocumentValidationError` pentru fisiere corupte,
        goale, fara strat de text sau in format neacceptat.
        """


class BaseTextCleaner(ABC):
    """Curata si normalizeaza textul extras (ING-2: `src/ingestion/text_cleaner.py`)."""

    @abstractmethod
    def clean(self, text: str) -> str:
        """Elimina caracterele de control invalide, repara despartirile la capat de rand
        si normalizeaza spatiile/diacriticele fara a distruge semantica.
        """

    def clean_document(self, parsed: ParsedDocument) -> ParsedDocument:
        """Curata toate segmentele unui `ParsedDocument`, eliminand segmentele goale."""
        cleaned_segments = []
        for segment in parsed.segments:
            cleaned_text = self.clean(segment.text)
            if cleaned_text:
                cleaned_segments.append(segment.model_copy(update={"text": cleaned_text}))
        return parsed.model_copy(update={"segments": cleaned_segments})


class BaseChunker(ABC):
    """Segmenteaza un document curatat in obiecte `DocumentChunk` (ING-2: `chunker.py`)."""

    @abstractmethod
    def chunk(
        self,
        parsed: ParsedDocument,
        config: ChunkingConfig,
        *,
        access_level: AccessLevel = AccessLevel.PUBLIC,
        collection: str | None = None,
        tags: list[str] | None = None,
    ) -> list[DocumentChunk]:
        """Imparte documentul in fragmente coerente pastrand metadatele si `access_level`."""


# ---------------------------------------------------------------------------
# Stratul 3 — Stocare Persistenta, Indexare si Regasire (RET-1, RET-2)
# ---------------------------------------------------------------------------


class BaseDocumentStorage(ABC):
    """Singurul modul autorizat sa acceseze baza SQLite de documente/fragmente (RET-1).

    Toate metodele de citire aplica filtrarea `access_level <= access_ctx.max_access_level`
    direct la nivelul interogarii SQLite.
    """

    @abstractmethod
    def initialize(self) -> None:
        """Initializeaza schema SQLite si migrarile necesare (idempotent)."""

    @abstractmethod
    def save_document(
        self,
        record: StoredDocumentRecord,
        access_ctx: AccessContext,
    ) -> DocumentMetadata:
        """Salveaza metadatele + referinta interna a documentului si returneaza
        `DocumentMetadata` (fara `storage_path`).
        """

    @abstractmethod
    def update_status(
        self,
        document_id: str,
        status: IndexingStatus,
        *,
        chunk_count: int | None = None,
        page_count: int | None = None,
        error_message: str | None = None,
    ) -> None:
        """Actualizeaza starea indexarii unui document."""

    @abstractmethod
    def save_chunks(self, chunks: Sequence[DocumentChunk]) -> None:
        """Persista fragmentele asociate unui document."""

    @abstractmethod
    def get_document(
        self,
        document_id: str,
        access_ctx: AccessContext,
    ) -> DocumentMetadata | None:
        """Returneaza metadatele documentului DOAR daca este vizibil pentru `access_ctx`."""

    @abstractmethod
    def get_internal_record(
        self,
        document_id: str,
        access_ctx: AccessContext,
    ) -> StoredDocumentRecord | None:
        """Uz strict intern (ex. reindexare / stergere din vault).

        Verifica `access_ctx` inainte de a expune `storage_path`.
        """

    @abstractmethod
    def list_documents(
        self,
        access_ctx: AccessContext,
        *,
        status: IndexingStatus | None = None,
        file_format: DocumentFormat | None = None,
        collection: str | None = None,
        tag: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[DocumentMetadata], int]:
        """Returneaza `(documente_autorizate, total_autorizate)` filtrate in SQL."""

    @abstractmethod
    def get_chunks_by_document(
        self,
        document_id: str,
        access_ctx: AccessContext,
    ) -> list[DocumentChunk]:
        """Returneaza fragmentele documentului DOAR daca apelantul are acces la el."""

    @abstractmethod
    def delete_document(
        self,
        document_id: str,
        access_ctx: AccessContext,
    ) -> bool:
        """Sterge documentul si fragmentele sale daca apelantul are drept de stergere."""


class BaseLexicalIndex(ABC):
    """Index lexical SQLite FTS5 cu suport pentru diacritice si BM25 (RET-1)."""

    @abstractmethod
    def index_chunks(self, chunks: Sequence[DocumentChunk]) -> None:
        """Adauga sau actualizeaza fragmentele in tabelul FTS5."""

    @abstractmethod
    def remove_document(self, document_id: str) -> None:
        """Elimina din indexul FTS5 toate fragmentele unui document."""

    @abstractmethod
    def search(
        self,
        query: SearchQuery,
        access_ctx: AccessContext,
    ) -> list[SearchResult]:
        """Executa cautarea BM25 filtrand fragmentele strict pe baza `access_ctx`."""


class BaseEmbeddingModel(ABC):
    """Model local offline de embeddings (ex. ONNX int8 pe RPi 4 — RET-2)."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Numele / identificatorul modelului local incarcat."""

    @property
    @abstractmethod
    def dimension(self) -> int:
        """Dimensiunea vectorilor de embedding generati (ex. 384)."""

    @abstractmethod
    def embed_texts(self, texts: Sequence[str]) -> list[list[float]]:
        """Calculeaza embeddings pentru un lot de fragmente (ingestie)."""

    @abstractmethod
    def embed_query(self, query_text: str) -> list[float]:
        """Calculeaza embedding-ul pentru o intrebare."""


class BaseVectorIndex(ABC):
    """Index vectorial persistent pe disc (FAISS / hnswlib / sqlite-vec — RET-2)."""

    @abstractmethod
    def add_chunks(
        self,
        chunks: Sequence[DocumentChunk],
        embeddings: Sequence[Sequence[float]],
    ) -> None:
        """Insereaza vectorii in index si persista starea pe disc."""

    @abstractmethod
    def remove_document(self, document_id: str) -> None:
        """Elimina vectorii aferenti unui document si persista modificarea."""

    @abstractmethod
    def search(
        self,
        query_embedding: Sequence[float],
        query: SearchQuery,
        access_ctx: AccessContext,
    ) -> list[SearchResult]:
        """Cauta cei mai apropiati vectori filtrand strict dupa `access_ctx`."""

    @abstractmethod
    def persist(self) -> None:
        """Salveaza atomic indexul pe disc pentru a supravietui repornirii RPi 4."""

    @abstractmethod
    def load(self) -> None:
        """Incarca indexul existent de pe disc la pornirea aplicatiei."""


class BaseHybridRetriever(ABC):
    """Orchestrator de regasire lexicala / semantica / hibrida (RET-2)."""

    @abstractmethod
    def retrieve(
        self,
        query: SearchQuery,
        access_ctx: AccessContext,
    ) -> tuple[list[SearchResult], TelemetryMetrics]:
        """Returneaza fragmentele autorizate ordonate dupa relevanta + metricile de timp."""


# ---------------------------------------------------------------------------
# Stratul 2B — Question Answering, Model Local si Citari (AI-1, AI-2)
# ---------------------------------------------------------------------------


class BaseLocalModel(ABC):
    """Conector pentru motorul de sinteza: extractiv rapid sau LLM local (AI-2)."""

    @property
    @abstractmethod
    def mode(self) -> SynthesisMode:
        """Modul de sinteza suportat de aceasta implementare."""

    @abstractmethod
    def synthesize(
        self,
        question: str,
        context_results: Sequence[SearchResult],
    ) -> str:
        """Genereaza/extrage raspunsul bazat EXCLUSIV pe `context_results`."""


class BaseCitationBuilder(ABC):
    """Construire si verificare automata a citarilor `[Doc, p. X]` (AI-2)."""

    @abstractmethod
    def build_citations(
        self,
        context_results: Sequence[SearchResult],
        answer_text: str,
        access_ctx: AccessContext,
    ) -> list[Citation]:
        """Construieste lista de citari verificabile si verifica `access_ctx`."""

    @abstractmethod
    def verify_citations(
        self,
        answer_text: str,
        citations: Sequence[Citation],
    ) -> bool:
        """Verifica faptul ca toate citarile din raspuns corespund fragmentelor sursa."""


class BaseQAPipeline(ABC):
    """Pipeline complet de Question-Answering cu prag anti-halucinatie (AI-1)."""

    @abstractmethod
    def answer(
        self,
        question: str,
        access_ctx: AccessContext,
        *,
        query_options: SearchQuery | None = None,
        synthesis_mode: SynthesisMode = SynthesisMode.EXTRACTIVE,
        relevance_threshold: float = 0.35,
    ) -> QAResponse:
        """Ruleaza regasirea autorizata, verifica pragul de incredere, sintetizeaza
        raspunsul si ataseaza citarile verificabile + telemetria completa.

        Trebuie sa:
        1. Apeleze Stratul 3 cu `access_ctx`.
        2. Aplice `AccessGuard.assert_search_results_authorized`.
        3. Refuze raspunsul (`answered=False`) daca scorul maxim < `relevance_threshold`
           sau daca nu exista fragmente accesibile, fara a divulga date din straturi superioare.
        """
