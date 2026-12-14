"""Gardieni de securitate si exceptii pentru izolarea pe straturi (Defense in Depth).

Responsabil: TL (#4 [TL-1]).

Modelul de securitate pe straturi garanteaza ca:
1. Utilizatorul (Stratul 0 - Frontend) interactioneaza DOAR cu Stratul 1 (API Gate).
2. Stratul 1 rezolva apelantul intr-un `AccessContext` imutabil si nu expune niciodata
   cai de fisiere interne, obiecte `StoredDocumentRecord` sau date peste `max_access_level`.
3. Stratul 3 (Storage & Retrieval) filtreaza resursele IN INTERIORUL interogarii pe baza
   `AccessContext`-ului.
4. Stratul 2 (QA / Synthesis) aplica o a doua verificare (`AccessGuard`) pe fragmentele
   si citarile primite, prevenind scurgerile chiar si in cazul unui bug in Stratul 3.
5. Resursele dintr-un strat superior sunt tratate ca inexistente (nu se divulga
   existenta documentelor sensibile catre utilizatori neautorizati).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TypeVar

from src.core.schemas import (
    AccessContext,
    AccessLevel,
    Citation,
    DocumentChunk,
    DocumentMetadata,
    SearchResult,
)

T = TypeVar("T")

STANDARD_NO_ANSWER_MESSAGE = (
    "Nu am gasit informatii relevante in documentele disponibile pentru aceasta intrebare."
)


class CoreError(Exception):
    """Exceptie de baza pentru erorile de domeniu din biblioteca RAG."""


class AccessDeniedError(CoreError):
    """Ridicata cand o operatie incalca politica de acces pe straturi."""


class LayerViolationError(CoreError):
    """Ridicata cand un obiect dintr-un strat inferior incearca sa treaca neautorizat
    intr-un strat superior (ex. fragment CONFIDENTIAL catre un context PUBLIC).
    """


class DocumentValidationError(CoreError):
    """Ridicata la incarcarea unui fisier corupt, gol sau in format neacceptat."""


class ResourceNotFoundError(CoreError):
    """Ridicata cand o resursa nu exista sau este ascunsa de stratul de acces."""


class AccessGuard:
    """Verificari reutilizabile la granitele dintre straturi (BE, RET, AI).

    Exemplu de utilizare:
    - In Stratul 3 (RET): `AccessGuard.filter_chunks(chunks, access_ctx)`
    - In Stratul 2 (AI):  `AccessGuard.assert_search_results_authorized(results, access_ctx)`
    - In Stratul 1 (BE):  `AccessGuard.assert_can_upload(access_ctx, requested_level)`
    """

    @staticmethod
    def assert_can_read(
        access_ctx: AccessContext,
        resource_level: AccessLevel,
        resource_collection: str | None = None,
        *,
        hide_existence: bool = True,
    ) -> None:
        """Verifica dreptul de citire.

        Cand `hide_existence=True` (implicit pentru rutele de citire), ridica
        `ResourceNotFoundError` in loc de `AccessDeniedError` pentru a preveni
        inferenta existentei documentelor sensibile.
        """
        if not access_ctx.can_read(resource_level, resource_collection):
            if hide_existence:
                raise ResourceNotFoundError("Resursa solicitata nu a fost gasita.")
            raise AccessDeniedError(
                "Nivelul de acces curent nu permite citirea acestei resurse."
            )

    @staticmethod
    def assert_can_upload(
        access_ctx: AccessContext,
        target_level: AccessLevel,
        target_collection: str | None = None,
    ) -> None:
        """Verifica permisiunea de incarcare/reindexare fara escaladare de privilegii."""
        if not access_ctx.can_upload:
            raise AccessDeniedError(
                "Contextul curent nu are permisiune de incarcare sau modificare documente."
            )
        if not access_ctx.can_write_at_level(target_level, target_collection):
            raise AccessDeniedError(
                "Nu puteti incarca un document intr-un strat superior nivelului propriu de acces."
            )

    @staticmethod
    def assert_can_delete(
        access_ctx: AccessContext,
        target_level: AccessLevel,
        target_collection: str | None = None,
    ) -> None:
        """Verifica permisiunea de stergere pe stratul documentului tinta."""
        if not access_ctx.can_delete:
            raise AccessDeniedError(
                "Contextul curent nu are permisiune de stergere documente."
            )
        if not access_ctx.can_delete_at_level(target_level, target_collection):
            raise ResourceNotFoundError("Resursa solicitata nu a fost gasita.")

    @staticmethod
    def filter_documents(
        documents: Iterable[DocumentMetadata],
        access_ctx: AccessContext,
    ) -> list[DocumentMetadata]:
        """Pastreaza doar documentele vizibile pentru `access_ctx`."""
        return [
            doc
            for doc in documents
            if access_ctx.can_read(doc.access_level, doc.collection)
        ]

    @staticmethod
    def filter_chunks(
        chunks: Iterable[DocumentChunk],
        access_ctx: AccessContext,
    ) -> list[DocumentChunk]:
        """Pastreaza doar fragmentele autorizate pentru `access_ctx`."""
        return [
            chunk
            for chunk in chunks
            if access_ctx.can_read(chunk.access_level, chunk.collection)
        ]

    @staticmethod
    def filter_search_results(
        results: Iterable[SearchResult],
        access_ctx: AccessContext,
    ) -> list[SearchResult]:
        """Filtreaza rezultatele de regasire si re-indexeaza rangurile (1..N)."""
        authorized: list[SearchResult] = []
        for res in results:
            if access_ctx.can_read(res.chunk.access_level, res.chunk.collection):
                authorized.append(
                    res.model_copy(update={"rank": len(authorized) + 1})
                )
        return authorized

    @staticmethod
    def assert_search_results_authorized(
        results: Iterable[SearchResult],
        access_ctx: AccessContext,
    ) -> None:
        """Verificare stricta (Defense in Depth) in Stratul 2 (AI/QA).

        Daca Stratul 3 ar returna vreodata un fragment peste nivelul apelantului,
        Stratul 2 blocheaza imediat executia cu `LayerViolationError` inainte ca
        textul sa ajunga la LLM sau la utilizator.
        """
        for res in results:
            if not access_ctx.can_read(res.chunk.access_level, res.chunk.collection):
                raise LayerViolationError(
                    "Incalcare a izolarii pe straturi: fragment neautorizat primit in Stratul QA."
                )

    @staticmethod
    def assert_citations_authorized(
        citations: Iterable[Citation],
        access_ctx: AccessContext,
    ) -> None:
        """Verifica inainte de serializare ca nicio citare nu provine dintr-un strat interzis."""
        for citation in citations:
            if citation.access_level > access_ctx.max_access_level:
                raise LayerViolationError(
                    "Incalcare a izolarii pe straturi: citare neautorizata blocata la iesire."
                )
