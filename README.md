---
title: Practice Desk
emoji: 📒
colorFrom: indigo
colorTo: blue
sdk: docker
app_port: 8000
pinned: false
---

# Practice Desk — Document Intelligence for Accountants

A self-serve, multi-tenant SaaS for accounting practices. Firms sign up, create client workspaces and assign accountants or client users. They upload invoices, scans, registers and agreements, inspect what was extracted (with page-level source anchors), and ask plain-language questions that are answered **only** from the evidence, with clickable citations to the original page.

* Built for the UBI SDE take-home assignment. Demo data is the supplied synthetic fixtures plus generated samples (`samples/`).
* No paid APIs and no GPU: everything runs on CPU with open-source components.

| | |
|---|---|
| Architecture & scale design | [HLD/](HLD/README.md) |
| Data model, API, access checks, jobs, schemas, sequences | [LLD/](LLD/README.md) |
| **Live demo** | https://browser-flux-sitemap-intimate.trycloudflare.com (demo password shared privately; see [SUBMISSION.md](SUBMISSION.md)) |
| Evaluation (21 repeatable checks, observed results) | [EVALUATION_REPORT.md](EVALUATION_REPORT.md) (local) · [EVALUATION_REPORT_LIVE.md](EVALUATION_REPORT_LIVE.md) (live URL, 21/21) |
| Reviewer walkthrough | [docs/DEMO_WALKTHROUGH.md](docs/DEMO_WALKTHROUGH.md) |
| Requirement → implementation → test | [docs/REQUIREMENTS_CHECKLIST.md](docs/REQUIREMENTS_CHECKLIST.md) |
| Deployment | [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) |
| Output contract (JSON export) | [LLD/06_output_schema.md](LLD/06_output_schema.md) |

## Features
* **Tenancy:** registration/login/logout; firms and one-person solo practices; roles owner / admin / accountant / client user; client workspaces; email-bound invitation codes; workspace assignments. Isolation is enforced on the server for files, status, extraction, search, chat history, exports and citation links. The active firm and client are always shown.
* **Upload:** PDF/PNG/JPEG, drag & drop, batches. Type is checked by magic bytes, plus size and quota checks. Exact-byte SHA-256 dedup per workspace. The upload returns a document ID immediately (202).
* **Background processing:** a persistent Postgres job queue and a separate worker. Status is Queued / Processing / Ready / Failed, with separate extraction and indexing stages. It uses bounded exponential-backoff retries, a manual retry, heartbeat-lease restart recovery, per-firm fair scheduling, an atomic "generation" index publish and demo fault injection.
* **Extraction:**
  * Native PDF text, or OCR (RapidOCR PP-OCRv5) for scans, photos and rotated images, with mixed pages handled per region.
  * Reading order is preserved, including two-column blocks. Dense tables (173-row register) and multi-page invoices are supported.
  * Invoice fields, line items, totals and reconciliation warnings. Missing values are `null`, and printed totals are never changed.
  * Parties and roles with the GSTIN printed in each party's own block.
  * Handwritten annotations are recognised; illegible or uncertain regions are flagged, not guessed.
  * Every field, row and flag has a document ID, a 1-based page and a bbox.
* **Inspection UI:** page viewer with highlights, transcription, tables, invoice data, parties, warnings and review flags, processing log, JSON export.
* **Chat:**
  * Hybrid retrieval (Postgres full-text + pgvector embeddings) at clause / table-row level, with section path and surrounding context, over Ready documents of the selected client only. Ask about one document or all of them.
  * Role-aware answers (seller vs bill-to vs manufacturer vs distributor vs GST registrant).
  * Conflicting periods and "overrides" clauses are shown side by side. Unsupported questions get "Not found in the indexed documents."
  * A bounded, tenant-scoped cache with a HIT/MISS badge, invalidated by the workspace index version.

## Architecture (short)
React SPA → FastAPI API → PostgreSQL 16 + pgvector (tenants, original files, jobs, extraction JSON, chunks with tsvector + vector, chats) ← worker process (claim → extract → index → publish). The same image runs as API, worker, or both. Diagrams: [HLD/01_architecture.md](HLD/01_architecture.md).

```
backend/app/
  main.py            FastAPI app (+ serves the built UI)       access.py   auth + firm/client checks
  models.py          SQLAlchemy tables                         security.py bcrypt, session tokens
  routers/           auth, firms, documents, chat              worker.py   background worker
  extraction/        pages (native/OCR/mixed), ocr, layout, entities, invoice, pipeline
  services/          documents (upload/dedup), jobs (queue), indexing, embeddings, search, answer, cache
backend/migrations/  Alembic          backend/scripts/  seed_demo, reindex, evaluate          backend/tests/  pytest
frontend/src/        React pages + components                frontend/e2e/  Playwright
HLD/  LLD/  docs/  samples/
```

## Technology choices (and changes from the suggested stack)
| Area | Choice | Reason |
|---|---|---|
| Frontend | React 18, Vite, Tailwind 3 | as suggested |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Alembic | as suggested |
| Database | PostgreSQL 16 + pgvector | data, queue, files, full-text and vectors in one transactional store |
| Queue | Postgres `jobs` table + `SELECT … FOR UPDATE SKIP LOCKED` | persistent, no extra service |
| PDF | **PyMuPDF only** (pdfplumber not used) | PyMuPDF gives words with coordinates; one geometric table builder works for both native text and OCR boxes |
| OCR | **RapidOCR 3 (PaddleOCR PP-OCRv5 English models on ONNX Runtime)** instead of Tesseract | measured on the fixtures: RapidOCR read the timber GSTIN `05DEMOX0205T1ZX` exactly and recognised "Recheck freight"; Tesseract 5.4 read `0SDEMOX020ST1ZX` and garbled quantities. pip-installable, CPU only |
| Embeddings | fastembed `BAAI/bge-small-en-v1.5` (ONNX, 384-d) | small, CPU, no torch |
| Answers | deterministic evidence-grounded composer; optional OpenAI-compatible LLM (off) | no paid API; no invented GSTINs or relationships; testable |
| Auth | bcrypt + opaque server-side session tokens | revocable logout; per-tab sessions |
| Files | stored in Postgres | durable on free hosting; object storage in production |

**External tools / models used (all open-source, no paid APIs):** PyMuPDF, RapidOCR + PP-OCRv5 ONNX models (downloaded from ModelScope at build time), ONNX Runtime, OpenCV, Pillow, fastembed + BAAI/bge-small-en-v1.5 (Hugging Face), PostgreSQL + pgvector, FastAPI, SQLAlchemy, Alembic, bcrypt, React, Vite, Tailwind, Playwright. Claude Code (an AI coding assistant) was used to help write this code.

## Input limits
| Limit | Default | Setting |
|---|---|---|
| Types | PDF, PNG, JPEG (magic bytes + matching extension) | – |
| File size | 25 MB | `MAX_UPLOAD_MB` |
| Files per upload batch | 20 | `MAX_FILES_PER_BATCH` |
| PDFs per client workspace | 50 | `MAX_PDFS_PER_WORKSPACE` |
| Images per client workspace | 100 | `MAX_IMAGES_PER_WORKSPACE` |
| Pages per PDF | 60 | `MAX_PDF_PAGES` |
| Image size | 40 megapixels | `MAX_IMAGE_MEGAPIXELS` |
Empty, unsupported, mismatched, oversized and over-quota files are rejected at upload with a reason. Damaged, encrypted or undecodable files fail in the worker as `Failed (extraction)` with a reason and are not retried.

## Prerequisites
Python 3.12, Node 20+, Docker (for PostgreSQL + pgvector). ~1 GB disk for models.

## Local setup
```bash
# 1. database (pgvector) on localhost:5433
docker compose up -d db

# 2. backend
python -m venv .venv
.venv/Scripts/activate            # Windows   (Linux/macOS: source .venv/bin/activate)
pip install -r backend/requirements.txt
cp .env.example backend/.env      # adjust if needed
cd backend
alembic upgrade head              # creates the schema (and the vector extension)

# 3. demo data: extract the assignment ZIP into ../fixtures, generate extra samples
python ../samples/generate_samples.py
DEMO_PASSWORD='choose-a-password' python -m scripts.seed_demo     # prints the demo accounts

# 4. run (two terminals)
uvicorn app.main:app --port 8000
python -m app.worker

# 5. frontend (dev server with /api proxy)  -> http://localhost:5173
cd ../frontend && npm install && npm run dev
#    or build once and let FastAPI serve it on :8000:  npm run build; set FRONTEND_DIST=../frontend/dist
```
**Everything in Docker instead (simplest; only Docker needed):**
```bash
# put the assignment ZIP's folder at fixtures/UBI_SDE_Dense_Demo_Fixtures  (samples/ is already in the repo)
docker compose up --build -d                                                          # db + api (UI on :8000) + worker; first build ~10-15 min
docker compose exec -e DEMO_PASSWORD='choose-a-password' api python -m scripts.seed_demo   # 3 firms, 9 demo users, 17 documents
# open http://localhost:8000 and log in, e.g. priya@northwind.demo / the password above (documents become Ready within a few minutes)
```
Ports can be changed with `PD_PORT` / `PD_DB_PORT`. Verified from an empty database: the seeded stack passes all 21 evaluation checks.

Configuration: see [.env.example](.env.example) (every setting is documented there; secrets only via environment).

## Tests and evaluation
```bash
cd backend
pytest -q                     # 43 tests: extraction, processing/retries/recovery, access control, search/cache (separate DB practicedesk_test)
python -m scripts.evaluate --base-url http://localhost:8000 --password <demo password>   # 21 black-box checks -> EVALUATION_REPORT.md
cd ../frontend
PD_PASSWORD=<demo password> npx playwright test   # 4 browser end-to-end tests against the running stack
```
Fixture-based tests skip if `fixtures/` is missing (the assignment ZIP is not redistributed in this repository).

## Demo accounts (after seeding)
| Email | Role | Access |
|---|---|---|
| owner@northwind.demo / admin@northwind.demo | owner / admin, Northwind Accounting LLP | all 4 client workspaces |
| priya@northwind.demo | accountant | Juniper Transit, Cedar Fulfilment, OCR & Recovery Lab |
| arjun@northwind.demo | accountant | Meridian Venue Works |
| unassigned@northwind.demo | accountant | none (for denial demos) |
| client@juniper.demo | client user | Juniper Transit only |
| owner@harbor.demo, ben@harbor.demo | Harbor Ledger Partners (second firm) | Harbor Retail Co |
| solo@mehta.demo | solo practice owner | Lotus Cafe |
The password is set by `DEMO_PASSWORD` when seeding and is shared privately. It is never committed.

## How extraction and search decide (summary)
* **Clean text** → native PDF text, so there is no OCR cost. **Dense tables** → the same native text plus geometric table recovery. **Difficult images** → OCR with rotation detection, deskew, a second pass on handwriting, and confidence-based review flags. Details: [LLD/07](LLD/07_extraction_pipeline.md).
* **OCR is invoked only** for image uploads, PDF pages without a usable text layer, and image regions inside digital pages. If OCR fails, the job retries a bounded number of times and then shows `Failed (extraction)` with the reason; native documents and search are unaffected.
* **Search** ranks clauses and table rows by how many of the question's specific (high-IDF) words they contain, plus embedding similarity. Below a threshold the answer is "Not found". Details: [LLD/08](LLD/08_search_and_cache.md), [LLD/09](LLD/09_answering.md).

## Limitations (honest list)
* **OCR errors that look confident:** on the handwritten receiving log, a handwritten "47" is read as "th" with high confidence, so it is not flagged. *Next step:* add a field-type check (a quantity column must be numeric → flag), and an optional handwriting-specialised recogniser (e.g. TrOCR) for cells in coloured ink.
* **Overlapping handwriting:** where a handwritten note overlaps printed text (timber page 1), only fragments are read; the rest is flagged for review rather than guessed.
* **Rule-based answer shapes:** structured answers cover roles/GSTIN, invoice totals, credit-note links, handwriting and clauses with conflicting periods. Other phrasings fall back to quoting the best sentence, which is less fluent than an LLM (an optional OpenAI-compatible LLM hook exists but is off).
* **Prototype scale:** the cache is per API process, vector search is exact per workspace, and original files are stored in Postgres. The production design ([HLD/02](HLD/02_scale_capacity_operations.md)) uses Redis, ANN indexes and object storage.
* **Invoice dates:** purely numeric dates are interpreted day-first (Indian convention).

## Deployment
The live demo runs the API, the worker and the UI against a managed Neon PostgreSQL (pgvector), published over HTTPS through a Cloudflare tunnel (`scripts/serve_public.ps1`). See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for that setup, the Docker image on Hugging Face Spaces, or any Docker host with `docker compose`.
