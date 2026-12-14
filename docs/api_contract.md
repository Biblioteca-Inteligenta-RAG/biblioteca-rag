# Contracte API — Backend ↔ Frontend (`/api/v1`)

**Responsabil:** Technical Lead (`#5 [TL-2]`)  
**Consumatori:** Backend (`src/backend/routes.py`) și Frontend (`src/frontend/`)  
**Scheme Pydantic asociate:** `src/core/api_schemas.py` și `src/core/schemas.py`

---

## 1. Principii Generale & Operare Offline

- **Base URL:** `/api/v1` (cale relativă, servită de același server FastAPI pe Raspberry Pi 4, ex. `http://<rpi-ip>:8000/api/v1`).
- **Zero dependențe externe (100% offline):** Frontend-ul nu încarcă resurse din CDN-uri externe și nu apelează domenii terțe.
- **Format date:** `application/json; charset=utf-8` (cu excepția `POST /api/v1/documents/upload`, care folosește `multipart/form-data`).
- **Documentație interactivă:** FastAPI generează automat OpenAPI/Swagger local la `/docs` și `/openapi.json` (cu fișierele Swagger UI găzduite local pentru modul offline).

---

## 2. Arhitectura de Securitate și Izolare pe Straturi

Pentru a preveni accesul neautorizat al utilizatorilor la date sensibile, sistemul aplică o **izolare strictă pe 5 straturi** (Defense in Depth):

```text
Stratul 0 — Frontend UI (Browser pe LAN)
   │  Trimite doar cereri HTTP/REST cu token de sesiune (X-Access-Token).
   │  Primește DOAR DTO-uri publice sanitizate (fără căi pe disc, fără ID-uri DB interne).
   ▼
Stratul 1 — Backend API & Access Gate (src/backend/)
   │  Rezolva server-side X-Access-Token → AccessContext imutabil (rol + max_access_level).
   │  Verifică permisiunile de scriere/ștergere și elimină câmpurile interne din răspuns.
   ▼
Stratul 2 — Service / Ingestion & QA Pipeline (src/ingestion/, src/ai/)
   │  Primește DOAR fragmente autorizate; aplică AccessGuard (a doua verificare).
   │  Refuză întrebările fără acoperire în stratul curent fără a dezvălui existența datelor ascunse.
   ▼
Stratul 3 — Data Access & Retrieval (src/retrieval/)
   │  Singurul strat cu acces la SQLite, FTS5 și indexul vectorial.
   │  Filtrează `access_level <= access_ctx.max_access_level` ÎN INTERIORUL interogării.
   ▼
Stratul 4 — Physical Vault (data/ pe Raspberry Pi 4)
      Fișierele brute PDF/TXT/MD, baza SQLite și indecșii nu sunt niciodată servite direct prin HTTP.
```

### Niveluri de Sensibilitate (`AccessLevel`)

| Nivel (`access_level`) | Rang | Descriere |
| :--- | :---: | :--- |
| `PUBLIC` | `0` | Documente publice din bibliotecă (implicit pentru sesiunile fără token și fluxul MVP) |
| `INTERNAL` | `1` | Documentație internă / suport de curs cu acces controlat |
| `CONFIDENTIAL` | `2` | Documente tehnice / organizaționale sensibile |
| `RESTRICTED` | `3` | Nivel maxim — strict controlat (doar roluri autorizate) |

### Reguli de Securitate pe API

1. **Header de autentificare:** `X-Access-Token: <token_local>` (opțional; lipsa lui rezolvă automat sesiunea în stratul `PUBLIC`, read-only sau conform configurării locale).
2. **Clientul NU decide propriul nivel de acces:** Serverul mapează tokenul în `AccessContext` (`BaseAccessPolicy`). Nu se acceptă override-uri de `max_access_level` din corpul cererii.
3. **Fără divulgarea existenței (Anti-Enumeration):**
   - `GET /api/v1/documents/{document_id}` returnează **`404 Not Found`** (NU `403`) dacă documentul aparține unui strat superior apelantului.
   - `POST /api/v1/qa/ask` returnează `answered: false` cu mesajul standard de refuz dacă răspunsul există doar într-un strat superior.
4. **Fără escaladare la upload:** Un utilizator nu poate încărca un document cu `access_level > ctx.max_access_level` (`403 Forbidden`).

---

## 3. Format Uniform de Eroare (`APIErrorResponse`)

Toate răspunsurile `4xx` și `5xx` respectă structura:

```json
{
  "error_code": "INVALID_FILE_FORMAT",
  "message": "Formatul fisierului nu este acceptat. Formate permise: PDF, TXT, MD.",
  "details": {
    "allowed_formats": ["pdf", "txt", "md"]
  },
  "request_id": "req-8f2a1c"
}
```

### Coduri HTTP și `error_code` standard

| HTTP | `error_code` | Când se returnează |
| :---: | :--- | :--- |
| `400` | `CORRUPT_OR_EMPTY_FILE` | Fișier gol, corupt sau PDF fără strat de text |
| `401` | `INVALID_ACCESS_TOKEN` | Header-ul `X-Access-Token` este invalid sau expirat |
| `403` | `ACCESS_DENIED` | Lipsă permisiune (`can_upload`/`can_delete`) sau încercare de upload peste nivelul propriu |
| `404` | `DOCUMENT_NOT_FOUND` | Document inexistent **sau** aflat într-un strat de acces superior |
| `413` | `FILE_TOO_LARGE` | Fișierul depășește limita configurată (recomandat `25 MB` pe RPi 4) |
| `415` | `INVALID_FILE_FORMAT` | Extensie / MIME neacceptat (altele decât `.pdf`, `.txt`, `.md`) |
| `422` | `VALIDATION_ERROR` | Parametri invalizi în corpul JSON sau query string (ex. `chunk_overlap >= chunk_size`) |
| `500` | `INTERNAL_ERROR` | Eroare neprevăzută pe server (fără stack trace în răspuns) |

---

## 4. Specificația Endpoint-urilor

### 4.1. `GET /api/v1/health`
Verifică starea serviciului, modul offline și resursele hardware ale Raspberry Pi 4.

- **Auth:** Opțional (`PUBLIC`).
- **Response `200 OK` (`HealthResponseDTO`):**

```json
{
  "status": "ok",
  "offline_mode": true,
  "document_count": 25,
  "chunk_count": 740,
  "index_size_bytes": 18432000,
  "ram_used_mb": 612.4,
  "ram_total_mb": 3906.0,
  "cpu_percent": 14.2,
  "uptime_seconds": 3612.5,
  "available_access_levels": ["PUBLIC", "INTERNAL", "CONFIDENTIAL", "RESTRICTED"]
}
```

---

### 4.2. `GET /api/v1/access/me`
Returnează profilul de acces rezolvat pentru tokenul curent, astfel încât Frontend-ul să afișeze stratul activ și să activeze/dezactiveze controalele de upload/ștergere.

- **Headers:** `X-Access-Token` (opțional).
- **Response `200 OK` (`AccessProfileDTO`):**

```json
{
  "actor_id": "student-01",
  "role": "student",
  "max_access_level": "INTERNAL",
  "max_access_rank": 1,
  "allowed_collections": ["apd", "sisteme-embedded"],
  "can_upload": true,
  "can_delete": false
}
```

---

### 4.3. `POST /api/v1/documents/upload`
Încarcă, validează, parsează, segmentează și indexează un document (`PDF`, `TXT` sau `MD`).

- **Headers:** `X-Access-Token` (necesită `can_upload: true`).
- **Content-Type:** `multipart/form-data`
- **Câmpuri form:**
  - `file` *(obligatoriu)* — fișier `.pdf`, `.txt`, `.md`
  - `access_level` *(opțional, implicit `"PUBLIC"`)* — `"PUBLIC" | "INTERNAL" | "CONFIDENTIAL" | "RESTRICTED"` (trebuie să fie `<= ctx.max_access_level`)
  - `collection` *(opțional)* — numele colecției/cursului (ex. `"apd"`)
  - `tags` *(opțional)* — listă separată prin virgulă (ex. `"curs,rag,rpi4"`)
  - `chunk_size` *(opțional, implicit `512`)* — `64..4096`
  - `chunk_overlap` *(opțional, implicit `64`)* — `0..1024`, `< chunk_size`
- **Response `201 Created` (`DocumentUploadResponse`):**

```json
{
  "document": {
    "document_id": "b1a7c9e2-4f3d-4c8a-9f11-1234567890ab",
    "filename": "curs_03_rag.pdf",
    "title": "Arhitecturi RAG Offline",
    "author": "Echipa 1",
    "file_format": "pdf",
    "file_size_bytes": 428190,
    "page_count": 14,
    "chunk_count": 38,
    "imported_at": "2026-12-14T14:30:00Z",
    "status": "indexed",
    "error_message": null,
    "access_level": "PUBLIC",
    "collection": "apd",
    "tags": ["curs", "rag"]
  },
  "telemetry": {
    "ingestion_ms": 1420.5,
    "embedding_ms": 890.2,
    "retrieval_ms": null,
    "synthesis_ms": null,
    "total_ms": 2310.7,
    "ram_used_mb": 684.1,
    "ram_percent": 17.5,
    "cpu_percent": 62.0
  }
}
```

---

### 4.4. `GET /api/v1/documents`
Listează exclusiv documentele autorizate pentru `AccessContext`-ul curent.

- **Query params (toate opționale):**
  - `status`: `pending | processing | indexed | failed`
  - `file_format`: `pdf | txt | md`
  - `collection`: string
  - `tag`: string
  - `limit`: `1..100` (implicit `50`)
  - `offset`: `>= 0` (implicit `0`)
- **Response `200 OK` (`DocumentListResponse`):**

```json
{
  "items": [
    {
      "document_id": "b1a7c9e2-4f3d-4c8a-9f11-1234567890ab",
      "filename": "curs_03_rag.pdf",
      "title": "Arhitecturi RAG Offline",
      "author": "Echipa 1",
      "file_format": "pdf",
      "file_size_bytes": 428190,
      "page_count": 14,
      "chunk_count": 38,
      "imported_at": "2026-12-14T14:30:00Z",
      "status": "indexed",
      "error_message": null,
      "access_level": "PUBLIC",
      "collection": "apd",
      "tags": ["curs", "rag"]
    }
  ],
  "total": 1,
  "limit": 50,
  "offset": 0
}
```

---

### 4.5. `GET /api/v1/documents/{document_id}`
Returnează detaliile unui singur document autorizat.

- **Response `200 OK`:** `DocumentPublicDTO`.
- **Response `404 Not Found`:** Document inexistent sau dintr-un strat superior.

---

### 4.6. `POST /api/v1/documents/{document_id}/reindex`
Re-parsează și re-indexează documentul din vault-ul intern (ex. cu un nou `chunk_size` / `chunk_overlap`).

- **Headers:** `X-Access-Token` (necesită `can_upload: true` și acces la stratul documentului).
- **Body (`DocumentReindexRequest`):**

```json
{
  "chunk_size": 384,
  "chunk_overlap": 48
}
```

- **Response `200 OK`:** `DocumentUploadResponse`.

---

### 4.7. `DELETE /api/v1/documents/{document_id}`
Șterge documentul din SQLite, FTS5, indexul vectorial și vault-ul intern de pe disc.

- **Headers:** `X-Access-Token` (necesită `can_delete: true` și acces la stratul documentului).
- **Response `200 OK` (`DocumentDeleteResponse`):**

```json
{
  "document_id": "b1a7c9e2-4f3d-4c8a-9f11-1234567890ab",
  "deleted": true
}
```

---

### 4.8. `POST /api/v1/qa/ask`
Endpoint-ul principal de Question-Answering cu citări verificabile, prag anti-halucinație și telemetrie defalcată.

- **Request (`QARequest`):**

```json
{
  "question": "Care este timpul maxim admis pentru regasirea fragmentelor pe Raspberry Pi 4?",
  "top_k": 5,
  "retrieval_mode": "hybrid",
  "synthesis_mode": "extractive",
  "relevance_threshold": 0.35,
  "document_ids": null,
  "collection": "apd",
  "tags": null
}
```

- **Response `200 OK` — Răspuns găsit (`QAResponseDTO`):**

```json
{
  "question": "Care este timpul maxim admis pentru regasirea fragmentelor pe Raspberry Pi 4?",
  "answer": "Regasirea fragmentelor relevante (fara etapa optionala de generare LLM) trebuie sa se incadreze sub 3 secunde pentru o colectie de minimum 25 de documente [proiect_apd1.pdf, p. 4].",
  "answered": true,
  "refusal_reason": null,
  "citations": [
    {
      "document_id": "b1a7c9e2-4f3d-4c8a-9f11-1234567890ab",
      "filename": "proiect_apd1.pdf",
      "chunk_id": "chk-014",
      "page_number": 4,
      "section_title": "6. Cerinte nefunctionale",
      "excerpt": "Timp de raspuns: Regasirea fragmentelor relevante (fara etapa optionala de generare LLM) trebuie sa se incadreze sub 3 secunde pentru o colectie de minimum 25 de documente (aprox. 500-1000 de fragmente).",
      "relevance_score": 0.89,
      "citation_label": "[proiect_apd1.pdf, p. 4]"
    }
  ],
  "confidence_score": 0.89,
  "synthesis_mode": "extractive",
  "retrieval_mode": "hybrid",
  "telemetry": {
    "ingestion_ms": null,
    "embedding_ms": 118.4,
    "retrieval_ms": 42.1,
    "synthesis_ms": 19.6,
    "total_ms": 180.1,
    "ram_used_mb": 635.0,
    "ram_percent": 16.3,
    "cpu_percent": 38.5
  }
}
```

- **Response `200 OK` — Întrebare în afara domeniului / sub prag / date în strat superior:**

```json
{
  "question": "Care este parola de administrator din fisierul confidential?",
  "answer": "Nu am gasit informatii relevante in documentele disponibile pentru aceasta intrebare.",
  "answered": false,
  "refusal_reason": "Scorul maxim de relevanta este sub pragul configurat sau nu exista fragmente relevante accesibile.",
  "citations": [],
  "confidence_score": 0.12,
  "synthesis_mode": "extractive",
  "retrieval_mode": "hybrid",
  "telemetry": {
    "ingestion_ms": null,
    "embedding_ms": 112.0,
    "retrieval_ms": 38.5,
    "synthesis_ms": 2.1,
    "total_ms": 152.6,
    "ram_used_mb": 634.2,
    "ram_percent": 16.2,
    "cpu_percent": 31.0
  }
}
```

---

### 4.9. `POST /api/v1/search`
Căutare directă de fragmente (utilă pentru explorare, depanare și benchmark-uri fără etapa de sinteză QA).

- **Request (`SearchRequest`):**

```json
{
  "query": "SQLite FTS5 BM25",
  "top_k": 5,
  "mode": "hybrid",
  "document_ids": null,
  "collection": null,
  "tags": null,
  "min_score": 0.1
}
```

- **Response `200 OK` (`SearchResponseDTO`):** returnează `results: list[SearchHitDTO]` + `telemetry`.

---

### 4.10. `GET /api/v1/telemetry/summary`
Sumar agregat pentru panoul de monitorizare din Frontend (latențe medii, `p95`, RAM și CPU curente).

- **Response `200 OK` (`TelemetrySummaryDTO`):**

```json
{
  "recent_operations": 42,
  "avg_retrieval_ms": 48.3,
  "avg_synthesis_ms": 21.7,
  "p95_total_ms": 245.0,
  "current_ram_used_mb": 638.5,
  "current_cpu_percent": 19.4
}
```
