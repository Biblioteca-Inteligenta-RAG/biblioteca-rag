# Bibliotecă Inteligentă Offline bazată pe RAG (Raspberry Pi 4)

**Proiect APD 1 — Echipa 1** (Achiziția și Prelucrarea Datelor, an universitar 2026–2027)  
**Platformă hardware țintă:** Raspberry Pi 4 Model B (Placa #1 — dedicată Echipei 1)

Sistem local, **100% offline**, pentru ingestia, indexarea semantică/hibridă și interogarea în limbaj natural (Question-Answering cu citări verificabile `[Doc, p. X]`) a documentelor în formatele **PDF, TXT și Markdown**, cu protecția datelor sensibile prin **izolare strictă pe straturi**.

---

## 1. Arhitectura pe Straturi și Securitatea Datelor

Aplicația aplică un model **Defense in Depth** pe 5 straturi, astfel încât utilizatorii din stratul de prezentare nu pot accesa niciodată direct fișierele brute, baza de date sau documentele dintr-un strat de sensibilitate superior:

1. **Stratul 0 — Frontend Web Local (`src/frontend/`):** Interfață offline (zero CDN extern). Trimite exclusiv cereri HTTP/REST și primește doar DTO-uri publice sanitizate.
2. **Stratul 1 — Backend API & Access Gate (`src/backend/`):** Rezolvă tokenul sesiunii într-un `AccessContext` imutabil (`PUBLIC < INTERNAL < CONFIDENTIAL < RESTRICTED`), verifică permisiunile și elimină câmpurile interne (`storage_path`, `sha256`).
3. **Stratul 2 — Ingestie & QA Pipeline (`src/ingestion/`, `src/ai/`):** Procesează documentele și construiește răspunsurile cu citări verificabile; aplică o a doua verificare (`AccessGuard`) pentru a bloca orice scurgere între straturi și refuză întrebările fără acoperire fără a dezvălui existența datelor restricționate.
4. **Stratul 3 — Stocare & Regăsire (`src/retrieval/`):** Singurul strat cu acces la SQLite, FTS5 și indexul vectorial. Filtrează `access_level <= access_ctx.max_access_level` direct în interogare.
5. **Stratul 4 — Physical Vault (`data/`):** Fișierele încărcate, baza SQLite și indecșii persistenți sunt izolați pe disc și nu sunt niciodată serviți ca fișiere statice prin HTTP.

Documentația completă a contractelor:
- Scheme de date și interfețe (`TL-1`): `src/core/schemas.py`, `src/core/security.py`, `src/core/interfaces.py`
- Contracte API REST (`TL-2`): `docs/api_contract.md` și `src/core/api_schemas.py`
- Arhitectură și decizii tehnice (`TL-4`): `docs/architecture.md`

---

## 2. Structura Repository-ului și Responsabilități

| Director / Fișier | Rol responsabil | Descriere |
| :--- | :--- | :--- |
| `src/core/` | **TL** | Scheme Pydantic, gardieni de securitate pe straturi, interfețe ABC, DTO-uri API |
| `src/ingestion/` | **ING-1**, **ING-2** | Extragere PDF (`pdf_parser.py`), parsare TXT/MD & curățare (`text_cleaner.py`), chunking (`chunker.py`) |
| `src/retrieval/` | **RET-1**, **RET-2** | Stocare SQLite CRUD (`storage.py`), FTS5 (`fts_index.py`), embeddings ONNX + index vectorial (`vector_index.py`), căutare hibridă (`hybrid_search.py`) |
| `src/ai/` | **AI-1**, **AI-2** | Pipeline QA & prag anti-halucinație (`qa_pipeline.py`), model local/extractiv (`local_model.py`), citări (`citation_builder.py`) |
| `src/backend/` | **BE** | Server FastAPI (`app.py`) și rute REST (`routes.py`) conform `docs/api_contract.md` |
| `src/frontend/` | **FE** | Interfață web locală 100% offline (HTML/CSS/JS fără CDN) |
| `scripts/` | **QA** | Instalare și serviciu `systemd` pe Raspberry Pi 4 (`setup_rpi.sh`, `biblioteca-rag.service`) |
| `tests/` | **QA**, **PM**, toți | Teste unitare, teste de integrare, `eval_questions.json` (30+ întrebări) și `benchmark_rpi.py` |
| `docs/` | **TL**, **PM**, **AI-2**, **QA** | `architecture.md`, `api_contract.md`, `ai_tradeoffs.md`, `performance_report.md`, `management/` |

---

## 3. Configurare Mediu de Dezvoltare (Local — Windows / Linux / macOS)

### Cerințe
- **Python 3.11+** (recomandat `3.11` sau `3.12` pentru compatibilitate optimă a wheel-urilor ARM64 pe Raspberry Pi 4)
- `git`

### Instalare pas cu pas

```bash
# 1. Clonare repository
git clone <URL-repo-biblioteca-rag>
cd biblioteca-rag

# 2. Creare si activare mediu virtual
python -m venv .venv

# Pe Linux / macOS / Raspberry Pi OS:
source .venv/bin/activate
# Pe Windows (PowerShell):
.\.venv\Scripts\Activate.ps1

# 3. Instalare proiect + dependente de dezvoltare
pip install --upgrade pip
pip install -e ".[vector,dev]"
# Sau alternativ, din fisierele requirements:
# pip install -r requirements-dev.txt
```

### Rulare teste și verificare cod

```bash
# Rulare suita de teste automate
pytest

# Verificare stil si erori statice (ruff)
ruff check src tests
```

---

## 4. Instalare și Operare 100% Offline pe Raspberry Pi 4

După faza inițială de instalare (când placa are temporar acces la rețea pentru descărcarea pachetelor și a modelelor locale), sistemul trebuie să ruleze complet fără internet.

### Pregătire dependențe & modele locale (o singură dată, cu internet)

```bash
# 1. Instalare pachete sistem si venv (script intretinut de QA)
bash scripts/setup_rpi.sh

# 2. (Optional) Pregatire wheelhouse offline pentru reinstalare fara internet
pip download -r requirements.txt -d wheelhouse/
# Instalare ulterioara 100% offline:
# pip install --no-index --find-links=wheelhouse -r requirements.txt

# 3. Plasarea modelelor locale (embeddings ONNX int8 / model QA optional) in directorul models/
# (directorul models/ este exclus din Git prin .gitignore)
```

### Pornire aplicație în modul offline (LAN)

```bash
# Deconectati accesul extern la internet si porniti serverul pe interfata LAN:
uvicorn src.backend.app:app --host 0.0.0.0 --port 8000
```

Sau ca serviciu de sistem (`systemd`, configurat în `scripts/biblioteca-rag.service`):

```bash
sudo systemctl enable --now biblioteca-rag.service
sudo systemctl status biblioteca-rag.service
```

Interfața web devine accesibilă în rețeaua locală la `http://<IP-Raspberry-Pi>:8000`.

---

## 5. Reguli de Workflow Git & GitHub (Obligatorii)

Conform cerințelor proiectului (Secțiunea 16):
- **Nu se fac commit-uri direct pe `main`.**
- Fiecare task este legat de un **GitHub Issue** asignat nominal și lucrat pe un branch dedicat:
  - `feature/<cod-task>-scurta-descriere` (ex. `feature/tl-1-core-schemas`)
  - `fix/<scurta-descriere>`
  - `docs/<scurta-descriere>`
- Integrarea în `main` se face exclusiv prin **Pull Request** cu **Code Review** aprobat de Technical Lead (sau un coleg din echipă).
- Nu se încarcă în repository fișiere temporare, baze de date (`data/*`), modele mari (`models/*`), credențiale sau date personale.
