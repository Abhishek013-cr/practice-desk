# Practice Desk — Project Progress

Living status file. A new session can resume from here. Status values:
`TODO` · `IN PROGRESS` · `DONE (tested)` · `BLOCKED (reason)`.
A feature is only marked DONE after it is implemented, integrated and tested.

## How to resume (local, Windows)

```
docker start practicedesk-db                      # pgvector Postgres on localhost:5433 (dev DB practicedesk, test DB practicedesk_test)
cd backend
..\.venv\Scripts\python -m uvicorn app.main:app --port 8000      # set FRONTEND_DIST=..\frontend\dist to serve the UI
..\.venv\Scripts\python -m app.worker
..\.venv\Scripts\python -m pytest -q                              # 43 tests, ~4-5 min
..\.venv\Scripts\python -m scripts.evaluate --password <DEMO_PASSWORD>   # writes ..\EVALUATION_REPORT.md
```
Local dev demo password used for seeding: set in DEMO_PASSWORD when running `scripts.seed_demo` (local value not committed).
Fixtures: extract the assignment ZIP into `fixtures/` (gitignored). Samples: `python samples/generate_samples.py`.

## Key decisions

| Area | Decision | Why |
|---|---|---|
| Backend | FastAPI + SQLAlchemy 2 + PostgreSQL 16 (pgvector) | One DB for data, jobs, files, FTS and vectors |
| Queue | `jobs` table + `FOR UPDATE SKIP LOCKED`, separate worker | Persistent, no Redis/Celery |
| PDF text | PyMuPDF + own geometric layout (rows, tables, XY-cut) | Same path for native words and OCR boxes; pdfplumber not needed |
| OCR | RapidOCR 3 (PP-OCRv5 EN mobile, ONNX CPU) + 90° rotation detect + deskew + 2nd pass on unread ink | Tesseract misread GSTIN on fixtures |
| Embeddings | fastembed bge-small-en-v1.5 (384-d) | CPU, small; keyword-only fallback |
| Search | FTS + pgvector candidates → coverage×IDF + cosine re-score; identifier priority | Explainable, calibrated "Not found" |
| Answers | Deterministic: roles/GSTIN facts, annotations, invoice fields, credit-note link, extractive clauses + conflict; optional OpenAI-compatible LLM | No paid API, no invented facts |
| Files | Postgres bytea | Persistent on free hosting |
| Auth | bcrypt + opaque session tokens (sha256 stored) | Revocable, per-tab sessions |

## Requirements checklist (status)

| # | Requirement | Status | Implementation | Test |
|---|---|---|---|---|
| 1 | Register/login/logout, sessions | DONE (tested) | routers/auth.py, security.py | test_access (logout, signup) |
| 2 | Firms, solo practice, roles | DONE (tested) | routers/firms.py, access.py | test_access |
| 3 | Workspaces, assignments, invites (email-bound codes) | DONE (tested) | routers/firms.py | test_access |
| 4 | Server-side firm+client isolation | DONE (tested) | access.py on every route | test_access, eval E16/E17 |
| 5 | Upload PDF/PNG/JPEG, batch, limits, validation | DONE (tested) | services/documents.py | test_processing |
| 6 | SHA-256 dedup; same name ≠ same doc | DONE (tested) | unique(workspace_id, sha256) | E11/E12 |
| 7 | Background jobs, states, separate stages | DONE (tested) | services/jobs.py, worker.py | E15 |
| 8 | Bounded retries/backoff, manual retry, idempotent, fault injection | DONE (tested) | jobs.py, indexing.py generations | E14, bounded-retry test |
| 9 | Restart recovery, fair scheduling, OCR bound | DONE (tested) | recover_stale, CLAIM_SQL cap, OCR semaphore | restart + fairness tests |
| 10 | Native/OCR/mixed, rotation, reading order, tables | DONE (tested) | extraction/pages.py, layout.py | test_extraction |
| 11 | Invoice fields, items, reconciliation | DONE (tested) | extraction/invoice.py | E1/E2/E4 |
| 12 | Handwriting + review flags | DONE (tested) | ocr.py, pages.py | E3 |
| 13 | Anchors (doc id, page, bbox) everywhere | DONE (tested) | pipeline.py | E18 |
| 14 | Inspection UI + JSON export | DONE (tested: e2e + screenshots) | DocumentDetail.jsx, /extraction?download | E18 (API) |
| 15 | Clause-level hybrid retrieval + context | DONE (tested) | services/search.py, indexing.py | E6 |
| 16 | Role-aware answers | DONE (tested) | services/answer.py | E7, steel-differs test |
| 17 | No-answer + conflicts | DONE (tested) | answer.py | E8, E6 |
| 18 | Cache scoped key, HIT/MISS, invalidation | DONE (tested) | services/cache.py, routers/chat.py | E19/E20 |
| 19 | Citations open original evidence | DONE (API tested; UI built) | PageViewer.jsx, page image endpoint | E18 |
| 20 | Frontend dashboard | DONE (tested) | frontend/src | Playwright 4/4 |
| 21 | Seed: 2+ firms, 2+ workspaces | DONE | scripts/seed_demo.py | used by evaluation |
| 22 | Automated tests + evaluation report | DONE | backend/tests, scripts/evaluate.py | 43 pytest pass; eval 21/21 |
| 23 | HLD/ and LLD/ | DONE | HLD/ (2 docs), LLD/ (11 docs) | reviewed against code |
| 24 | README, .env.example, Docker, compose | DONE (tested) | README, docs/, Dockerfile | image built (1.74 GB); container as non-root + HF offline: migrated fresh DB, OCR'd PNG, indexed 24-page PDF, answered clause question, served UI |
| 25 | Deployment (public URL) | DONE (tested) via fallback: PC + Neon + Cloudflare quick tunnel (scripts/serve_public.ps1). HF Space code uploaded but HF refuses to run it (free cpu-basic quota limit=0 on this account; needs PRO) | Dockerfile ROLE=all, scripts/deploy_hf_space.py, scripts/serve_public.ps1 | public URL: health ok, UI + assets 200, bad login 401 |
| 26 | Public GitHub repo + SHA | DONE: github.com/Abhishek013-cr/practice-desk (push the latest commits before submitting the SHA) | | |

## Test results (actual)

- `pytest -q` full suite: 43 passed in two consecutive full runs (~4-5 min). One earlier full run (right after the evaluation script) showed 5 failures in test_search; not reproduced in 2 full reruns, 1 isolated run, and 3 consecutive runs of test_processing+test_search (22/22 each). Cause unknown; recorded as a possible intermittent issue.
- Playwright e2e (frontend/e2e): 4/4 passed against the local stack.
- `scripts/evaluate.py` against local stack: first run 19/21 (E10 identifier ranking, E20 framing word "mentions"); both fixed; second run 21/21. Report: EVALUATION_REPORT.md.

## Remaining tasks

1. Live demo: `powershell -ExecutionPolicy Bypass -File scripts\serve_public.ps1` (URL in .run\public_url.txt; keep the PC awake). If HF PRO is bought later: restart the Space (code already uploaded, secrets set).
2. Run `scripts.evaluate --base-url <live URL> --out ../EVALUATION_REPORT_LIVE.md` with the demo password used for the Neon seed.
3. `git push origin main`; submit the live URL + HEAD SHA.

## Known limitations (for README)

- Handwritten "47" on the receiving log is read as "th" with high confidence (OCR error not caught by confidence).
- Timber page-1 handwritten note overlapping printed text is only partly read; rest flagged for review.
- Answer composer is rule-based; questions outside the supported shapes fall back to extractive sentences.
- Cache is per API process (production: Redis with the same key).
