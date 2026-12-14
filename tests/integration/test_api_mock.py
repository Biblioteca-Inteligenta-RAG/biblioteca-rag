import pytest
from fastapi.testclient import TestClient

from src.backend import config
from src.backend.app import app


@pytest.fixture(autouse=True)
def folder_temporar(tmp_path, monkeypatch):
    """Fiecare test folosește un folder temporar gol pentru upload."""
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path)


client = TestClient(app)


# ---------- /health ----------
def test_health():
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    corp = r.json()
    assert corp["status"] == "ok"
    assert corp["offline_mode"] is True
    assert corp["document_count"] == 0
    assert corp["ram_used_mb"] > 0
    assert corp["ram_total_mb"] >= corp["ram_used_mb"]
    assert "PUBLIC" in corp["available_access_levels"]


def test_health_numara_documentele(monkeypatch):
    from src.backend import services

    monkeypatch.setattr(services, "ingest_document", lambda path: {"pages": 1, "chunks": 4})
    client.post("/api/v1/documents/upload", files={"file": ("a.txt", b"salut")})
    client.post("/api/v1/documents/upload", files={"file": ("b.txt", b"salut")})
    corp = client.get("/api/v1/health").json()
    assert corp["document_count"] == 2
    assert corp["chunk_count"] == 8

    # ---------- CORS ----------
def test_cors_permite_alta_origine():
    r = client.get("/api/v1/health", headers={"Origin": "http://localhost:3000"})
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "*"


# ---------- /access/me ----------
def test_access_me_fara_token():
    r = client.get("/api/v1/access/me")
    assert r.status_code == 200
    corp = r.json()
    assert corp["max_access_level"] == "PUBLIC"
    assert corp["max_access_rank"] == 0
    assert corp["can_upload"] is True
    assert corp["can_delete"] is True


def test_access_me_cu_token_ramane_public():
    r = client.get("/api/v1/access/me", headers={"X-Access-Token": "orice"})
    assert r.status_code == 200
    assert r.json()["max_access_level"] == "PUBLIC"


# ---------- /telemetry/summary ----------
def test_telemetry_summary():
    client.post("/api/v1/search", json={"query": "test"})
    r = client.get("/api/v1/telemetry/summary")
    assert r.status_code == 200
    corp = r.json()
    assert corp["recent_operations"] >= 1
    assert corp["avg_retrieval_ms"] is not None
    assert corp["p95_total_ms"] >= 0
    assert corp["current_ram_used_mb"] > 0
    assert 0 <= corp["current_cpu_percent"] <= 100


# ---------- /search ----------
def test_search_ok():
    r = client.post("/api/v1/search", json={"query": "ce este python?"})
    assert r.status_code == 200
    corp = r.json()
    assert corp["query"] == "ce este python?"
    assert corp["results"] == []
    assert corp["mode"] == "hybrid"  # valoarea implicită din contract
    assert corp["telemetry"]["retrieval_ms"] >= 0
    assert corp["telemetry"]["total_ms"] >= 0


def test_search_cu_toti_parametrii():
    r = client.post(
        "/api/v1/search",
        json={
            "query": "fotosinteza",
            "top_k": 3,
            "mode": "lexical",
            "document_ids": ["doc_00000000"],
            "collection": "biologie",
            "tags": ["clasa-9"],
            "min_score": 0.2,
        },
    )
    assert r.status_code == 200
    assert r.json()["mode"] == "lexical"


def test_search_top_k_prea_mare():
    r = client.post("/api/v1/search", json={"query": "test", "top_k": 21})
    assert r.status_code == 422
    assert r.json()["error_code"] == "VALIDATION_ERROR"


def test_search_mode_necunoscut():
    r = client.post("/api/v1/search", json={"query": "test", "mode": "magic"})
    assert r.status_code == 422
    assert r.json()["error_code"] == "VALIDATION_ERROR"


def test_search_intoarce_rezultatele_din_servicii(monkeypatch):
    from src.backend import services
    from src.core.api_schemas import SearchHitDTO

    hit = SearchHitDTO(
        rank=1,
        chunk_id="chunk_1",
        document_id="doc_00000000",
        filename="curs.pdf",
        page_number=4,
        text="Fotosinteza are loc în cloroplaste.",
        score=0.9,
        citation_label="curs.pdf, p. 4",
        access_level="PUBLIC",
    )
    monkeypatch.setattr(services, "search_chunks", lambda request: [hit])
    r = client.post("/api/v1/search", json={"query": "fotosinteza"})
    assert r.status_code == 200
    rezultat = r.json()["results"][0]
    assert rezultat["rank"] == 1
    assert rezultat["filename"] == "curs.pdf"
    assert rezultat["citation_label"] == "curs.pdf, p. 4"


def test_search_query_gol():
    r = client.post("/api/v1/search", json={"query": "   "})
    assert r.status_code == 422
    assert r.json()["error_code"] == "VALIDATION_ERROR"


def test_search_lipsa_query():
    r = client.post("/api/v1/search", json={})
    assert r.status_code == 422
    assert r.json()["error_code"] == "VALIDATION_ERROR"


# ---------- /qa ----------
def test_qa_ok():
    r = client.post("/api/v1/qa/ask", json={"question": "Ce este fotosinteza?"})
    assert r.status_code == 200
    corp = r.json()
    assert corp["answered"] is True
    assert corp["question"] == "Ce este fotosinteza?"
    assert len(corp["citations"]) > 0
    assert corp["citations"][0]["citation_label"]
    assert corp["synthesis_mode"] == "extractive"
    assert corp["retrieval_mode"] == "hybrid"
    assert corp["telemetry"]["total_ms"] >= 0


def test_qa_cu_toti_parametrii():
    r = client.post(
        "/api/v1/qa/ask",
        json={
            "question": "Ce este fotosinteza?",
            "top_k": 3,
            "retrieval_mode": "semantic",
            "synthesis_mode": "generative",
            "relevance_threshold": 0.5,
            "collection": "biologie",
        },
    )
    assert r.status_code == 200
    assert r.json()["retrieval_mode"] == "semantic"
    assert r.json()["synthesis_mode"] == "generative"


def test_qa_prag_invalid():
    r = client.post("/api/v1/qa/ask", json={"question": "test", "relevance_threshold": 1.5})
    assert r.status_code == 422
    assert r.json()["error_code"] == "VALIDATION_ERROR"


def test_qa_refuz_fara_surse(monkeypatch):
    from src.backend import services
    from src.core.schemas import QAResponse, TelemetryMetrics

    monkeypatch.setattr(
        services,
        "answer_question",
        lambda request: QAResponse(
            question=request.question,
            answer="Nu am găsit informația în documente.",
            answered=False,
            refusal_reason="NO_RELEVANT_CONTEXT",
            telemetry=TelemetryMetrics(total_ms=1.0),
        ),
    )
    r = client.post("/api/v1/qa/ask", json={"question": "Cine a câștigat Cupa?"})
    assert r.status_code == 200
    corp = r.json()
    assert corp["answered"] is False
    assert corp["refusal_reason"] == "NO_RELEVANT_CONTEXT"
    assert corp["citations"] == []


def test_qa_intrebare_goala():
    r = client.post("/api/v1/qa/ask", json={"question": "   "})
    assert r.status_code == 422
    assert r.json()["error_code"] == "VALIDATION_ERROR"


def test_qa_lipsa_intrebare():
    r = client.post("/api/v1/qa/ask", json={})
    assert r.status_code == 422
    assert r.json()["error_code"] == "VALIDATION_ERROR"


# ---------- /upload ----------
def test_upload_ok():
    r = client.post("/api/v1/documents/upload", files={"file": ("notite.txt", b"Salut")})
    assert r.status_code == 201
    corp = r.json()
    assert corp["document"]["filename"] == "notite.txt"
    assert corp["document"]["file_size_bytes"] == 5
    # telemetria din contract (TelemetryMetrics)
    assert corp["telemetry"]["total_ms"] >= 0
    assert corp["telemetry"]["ingestion_ms"] >= 0
    assert corp["telemetry"]["ram_used_mb"] > 0


def test_limita_implicita_este_25_mb():
    assert config.MAX_UPLOAD_BYTES == 25 * 1024 * 1024


def test_upload_tip_nepermis():
    r = client.post("/api/v1/documents/upload", files={"file": ("poza.png", b"abc")})
    assert r.status_code == 415
    assert r.json()["error_code"] == "INVALID_FILE_FORMAT"


def test_upload_fisier_gol():
    r = client.post("/api/v1/documents/upload", files={"file": ("gol.txt", b"")})
    assert r.status_code == 400
    assert r.json()["error_code"] == "CORRUPT_OR_EMPTY_FILE"


def test_upload_prea_mare(monkeypatch):
    monkeypatch.setattr(config, "MAX_UPLOAD_BYTES", 10)
    r = client.post("/api/v1/documents/upload", files={"file": ("mare.txt", b"x" * 100)})
    assert r.status_code == 413
    assert r.json()["error_code"] == "FILE_TOO_LARGE"
    assert r.json()["details"]["max_bytes"] == 10


# ---------- /documents ----------
def test_documents_lista_goala():
    r = client.get("/api/v1/documents")
    assert r.status_code == 200
    assert r.json() == {"items": [], "total": 0, "limit": 50, "offset": 0}


def test_documents_lista_dupa_upload():
    client.post("/api/v1/documents/upload", files={"file": ("nota.txt", b"salut")})
    r = client.get("/api/v1/documents")
    assert r.json()["total"] == 1
    doc = r.json()["items"][0]
    assert doc["filename"] == "nota.txt"
    # câmpurile din contractul DocumentPublicDTO
    assert doc["title"] == "nota"
    assert doc["file_format"] == "txt"
    assert doc["file_size_bytes"] == 5
    assert doc["chunk_count"] == 0
    assert doc["status"] == "pending"
    assert doc["access_level"] == "PUBLIC"
    assert doc["tags"] == []
    assert "imported_at" in doc
    assert "stored_as" not in doc  # câmpurile interne nu ies din server


def test_documents_paginare():
    for nume in ("a.txt", "b.txt", "c.txt"):
        client.post("/api/v1/documents/upload", files={"file": (nume, b"salut")})
    r = client.get("/api/v1/documents?limit=2&offset=1")
    corp = r.json()
    assert corp["total"] == 3
    assert corp["limit"] == 2
    assert corp["offset"] == 1
    assert len(corp["items"]) == 2


def test_documents_filtru_dupa_format():
    client.post("/api/v1/documents/upload", files={"file": ("a.txt", b"salut")})
    client.post("/api/v1/documents/upload", files={"file": ("b.md", b"# salut")})
    r = client.get("/api/v1/documents?file_format=md")
    assert r.json()["total"] == 1
    assert r.json()["items"][0]["filename"] == "b.md"


def test_documents_limita_invalida():
    r = client.get("/api/v1/documents?limit=0")
    assert r.status_code == 422
    assert r.json()["error_code"] == "VALIDATION_ERROR"


def test_documents_stergere():
    document_id = client.post(
        "/api/v1/documents/upload", files={"file": ("nota.txt", b"salut")}
    ).json()["document"]["document_id"]
    r = client.delete(f"/api/v1/documents/{document_id}")
    assert r.status_code == 200
    assert r.json() == {"document_id": document_id, "deleted": True}
    assert client.get("/api/v1/documents").json()["total"] == 0


def test_documents_stergere_inexistent():
    r = client.delete("/api/v1/documents/doc_00000000")
    assert r.status_code == 404
    assert r.json()["error_code"] == "DOCUMENT_NOT_FOUND"


# ---------- /metrics ----------
def test_metrics():
    client.post("/api/v1/search", json={"query": "test"})
    r = client.get("/api/v1/metrics")
    assert r.status_code == 200
    corp = r.json()
    assert corp["requests"]["search"] >= 1
    assert "ram_mb" in corp
    assert "cpu_percent" in corp

# ---------- reindexare ----------
def test_documents_reindexare():
    document_id = client.post(
        "/api/v1/documents/upload", files={"file": ("nota.txt", b"salut")}
    ).json()["document"]["document_id"]
    r = client.post(f"/api/v1/documents/{document_id}/reindex")
    assert r.status_code == 200
    corp = r.json()
    assert corp["document"]["document_id"] == document_id
    assert corp["telemetry"]["total_ms"] >= 0


def test_documents_reindexare_cu_parametri(monkeypatch):
    from src.backend import services

    document_id = client.post(
        "/api/v1/documents/upload", files={"file": ("nota.txt", b"salut")}
    ).json()["document"]["document_id"]
    monkeypatch.setattr(services, "ingest_document", lambda path: {"pages": 2, "chunks": 9})
    r = client.post(
        f"/api/v1/documents/{document_id}/reindex",
        json={"chunk_size": 256, "chunk_overlap": 32},
    )
    assert r.status_code == 200
    assert r.json()["document"]["chunk_count"] == 9
    assert r.json()["document"]["status"] == "indexed"


def test_documents_reindexare_overlap_prea_mare():
    document_id = client.post(
        "/api/v1/documents/upload", files={"file": ("nota.txt", b"salut")}
    ).json()["document"]["document_id"]
    r = client.post(
        f"/api/v1/documents/{document_id}/reindex",
        json={"chunk_size": 100, "chunk_overlap": 200},
    )
    assert r.status_code == 422
    assert r.json()["error_code"] == "VALIDATION_ERROR"


def test_documents_detaliu():
    document_id = client.post(
        "/api/v1/documents/upload", files={"file": ("raport.pdf", b"%PDF-1.4 test")}
    ).json()["document"]["document_id"]
    r = client.get(f"/api/v1/documents/{document_id}")
    assert r.status_code == 200
    corp = r.json()
    assert corp["document_id"] == document_id
    assert corp["filename"] == "raport.pdf"
    assert corp["file_format"] == "pdf"


def test_documents_detaliu_inexistent():
    r = client.get("/api/v1/documents/doc_00000000")
    assert r.status_code == 404
    assert r.json()["error_code"] == "DOCUMENT_NOT_FOUND"


def test_documents_detaliu_id_invalid():
    r = client.get("/api/v1/documents/..%2Fsecret")
    assert r.status_code in (404, 405)


def test_documents_reindexare_inexistent():
    r = client.post("/api/v1/documents/doc_00000000/reindex")
    assert r.status_code == 404
    assert r.json()["error_code"] == "DOCUMENT_NOT_FOUND"


def test_metrics_numara_intrebarile():
    client.post("/api/v1/qa/ask", json={"question": "Ce este fotosinteza?"})
    assert client.get("/api/v1/metrics").json()["requests"]["qa"] >= 1


def test_metrics_percentile():
    client.post("/api/v1/search", json={"query": "test"})
    corp = client.get("/api/v1/metrics").json()
    latenta = corp["latency_ms"]["search"]
    assert set(latenta) == {"avg", "p50", "p95"}
    assert latenta["p95"] >= latenta["p50"]


# ---------- /docs offline ----------
def test_docs_fara_internet():
    r = client.get("/docs")
    assert r.status_code == 200
    assert "/static/swagger-ui-bundle.js" in r.text
    assert "cdn.jsdelivr.net" not in r.text
    assert client.get("/static/swagger-ui-bundle.js").status_code == 200


# ---------- stare documente și robustețe ----------
def test_upload_format_si_status():
    r = client.post("/api/v1/documents/upload", files={"file": ("nota.md", b"# Salut")})
    corp = r.json()["document"]
    assert corp["file_format"] == "md"
    assert corp["status"] == "pending"
    assert not list(config.UPLOAD_DIR.glob("*.tmp"))


def test_upload_cu_modul_ing_devine_indexed(monkeypatch):
    from src.backend import services

    monkeypatch.setattr(services, "ingest_document", lambda path: {"pages": 3, "chunks": 7})
    corp = client.post(
        "/api/v1/documents/upload", files={"file": ("nota.txt", b"salut")}
    ).json()["document"]
    assert corp["status"] == "indexed"
    assert corp["page_count"] == 3
    assert client.get("/api/v1/documents").json()["items"][0]["chunk_count"] == 7


def test_upload_procesare_esuata_nu_blocheaza_serverul(monkeypatch):
    from src.backend import services

    def strica(path):
        raise ValueError("PDF corupt")

    monkeypatch.setattr(services, "ingest_document", strica)
    r = client.post("/api/v1/documents/upload", files={"file": ("rau.txt", b"salut")})
    assert r.status_code == 400
    assert r.json()["error_code"] == "CORRUPT_OR_EMPTY_FILE"
    assert not list(config.UPLOAD_DIR.glob("doc_*"))
    assert client.get("/api/v1/health").status_code == 200


def test_documents_fisa_stricata_nu_blocheaza_lista():
    client.post("/api/v1/documents/upload", files={"file": ("nota.txt", b"salut")})
    (config.UPLOAD_DIR / "doc_aaaaaaaa.json").write_text("{nu e json", encoding="utf-8")
    r = client.get("/api/v1/documents")
    assert r.status_code == 200
    assert r.json()["total"] == 1


# ---------- telemetrie completă ----------
def test_metrics_complete():
    client.post("/api/v1/documents/upload", files={"file": ("nota.txt", b"salut")})
    client.post("/api/v1/search", json={"query": "test"})
    date = client.get("/api/v1/metrics").json()
    for cheie in [
        "uptime_s", "requests", "latency_ms", "stages_ms",
        "ingest", "ram_mb", "ram_mb_idle", "ram_mb_peak",
        "cpu_percent", "cpu_percent_per_core", "storage",
    ]:
        assert cheie in date
    assert "kb_per_s" in date["ingest"]
    assert "documents_bytes" in date["storage"]
    assert "index_bytes" in date["storage"]
    assert "ingest" in date["stages_ms"]
    assert "search" in date["stages_ms"]
