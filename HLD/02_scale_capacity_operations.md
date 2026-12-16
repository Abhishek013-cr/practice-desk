# HLD 02 — Production design for thousands of accountants

The prototype proves the workflows on one container + one database. This document is the **proposed** production design; nothing here is deployed.

## Assumptions
| Quantity | Assumption | Notes |
|---|---|---|
| Registered accountants | 5,000 across ~800 firms (many solo, a few with 50+ staff) | |
| Daily active | 30 % → 1,500; filing-week peak 2× → 3,000 | |
| Document inflow | 40 docs / active accountant / day → 60,000/day normal, 120,000/day peak | client batch uploads are bursty |
| Pages per document | average 3 (invoices 1–2, agreements/registers 7–30) → 180k–360k pages/day | |
| Pages needing OCR | 30 % (scans, photos, mixed packets) → 54k–108k OCR pages/day | |
| Queries | 30 questions / active user / day → 45k–90k/day; peak hour 15 % → ~4 queries/s, bursts 10/s | |
| Upload sizes | average 300 KB, max 25 MB | |

## Capacity calculation
| Resource | Measured in the prototype | Peak need | Sizing |
|---|---|---|---|
| OCR | 5–15 s per page on one laptop CPU core-set (fixtures: scanned PNG 9.7 s, 2-page timber scan 28–33 s, registration scan 11 s) | 108k OCR pages/day, ~70 % of them in 8 working hours → ~9,500 pages/h | ~10 s/page → 1 worker process ≈ 360 pages/h → **~27 OCR worker processes** at peak (+50 % headroom ≈ 40, e.g. 10 × 4-vCPU nodes, autoscaled to ~3 off-peak) |
| Native extraction | 24-page agreement in 0.14–0.27 s | 250k native pages/day | a few cores; never the bottleneck |
| Embedding | bge-small on CPU (batch 32) | ~40 chunks/page × 360k pages = 14 M chunks/day peak — **estimate, not measured** | separate embedding workers; batch; GPU optional later |
| Query path | one cache MISS ≈ 240 ms end-to-end locally; HIT ≈ a few ms | 10 queries/s bursts | 3–4 API replicas (2 vCPU) with headroom |
| Storage – files | – | 120k × 300 KB ≈ 36 GB/day peak, ~5 TB/year | object storage (S3/GCS) with lifecycle rules |
| Storage – vectors | 384 × 4 B = 1.5 KB/chunk | ~1–2 TB/year incl. text + tsvector | Postgres partitioned by firm hash; HNSW per partition; or a dedicated vector store |

## What scales separately
```mermaid
flowchart LR
  LB[Load balancer / CDN] --> API1[API replicas<br/>stateless]
  API1 --> R[(Redis: search cache,<br/>rate limits)]
  API1 --> S3[(Object storage:<br/>originals, page images)]
  API1 --> PGP[(Postgres primary:<br/>tenants, jobs, metadata)]
  API1 --> PGR[(Read replicas / search shards:<br/>chunks, vectors by firm partition)]
  API1 --> QB[[Queue: per-firm lanes]]
  QB --> NX[Native extraction workers]
  QB --> OCR[OCR workers<br/>autoscaled on queue age]
  NX & OCR --> EMB[Embedding/indexing workers]
  EMB --> PGR
```
* API replicas scale on CPU/latency; OCR workers scale on **oldest-queued-job age** (not CPU); embedding workers on index backlog; search shards on query latency and size.
* Native and OCR work get separate queues so a flood of scans never delays clean PDFs.

## Detecting a growing backlog or slower queries
| Signal | Source in this code | Alert (example) |
|---|---|---|
| Queue depth by status and firm | `jobs` table (`queue_stats`, `/api/firms/{id}/ops`) | queued > 5,000 for 10 min |
| **Age of the oldest eligible queued job** | `queue_age_seconds` | > 5 min (OCR), > 1 min (native) |
| Processing time per page / per stage | `job_events` (`processing` → `extracted` → `indexed`) | p95 OCR page > 30 s |
| Retry / failure rate by stage | `retry_scheduled`, `failed` events, `error_stage` | > 5 % in 15 min |
| Stale-lease recoveries | `recovered` events | any spike = worker crash loop |
| Query latency p50/p95 and cache hit ratio | `meta.latency_ms`, log line `cache=HIT/MISS`, cache stats | p95 > 2 s; hit ratio drop after deploy |
| "Not found" rate | `found=false` in chat payloads | sudden rise = index or model problem |

## Bounding OCR so one busy firm cannot starve others
1. **Per-firm running cap** — a job is claimable only while its firm has fewer than `MAX_RUNNING_JOBS_PER_FIRM` jobs in progress (implemented, tested).
2. **Fair ordering** — firms with fewer running jobs are served first, then oldest job (implemented). Production: weighted round-robin lanes per firm (deficit round robin by pages, not jobs, so one 60-page scan counts as 60 units).
3. **Per-process OCR semaphore** and bounded pages per document (`MAX_PDF_PAGES`), pixel limits (implemented).
4. Production additions: per-firm daily OCR page quota with a visible "queued — quota" state; priority lane for interactive single uploads vs bulk batches.

## Slow or unavailable dependencies
| Dependency | Behaviour |
|---|---|
| OCR engine fails / times out | Transient job error → retries with exponential backoff (3 attempts) → `Failed (extraction)` with reason; manual Retry later. Native PDFs and search continue. Production: circuit breaker per OCR pool; pause OCR lane rather than burning retries; job keeps its place. |
| Embedding model unavailable | Index keyword-only (search still works, lower recall); retrieval config in the cache key changes; re-index later with `scripts/reindex.py`. |
| Optional LLM slow/down | 20 s timeout → extractive answer returned. |
| Database | API returns 503 health / generic errors; worker loop backs off; no work is lost (jobs are rows). |
| Worker crash | Heartbeat lease expires → job re-queued (counts as an attempt). |

## Storage, indexing and cost trade-offs
* **Postgres-for-everything** (prototype) keeps cost at one free/low-tier DB and gives transactional publish; the cost is DB size and contention. At scale: originals → object storage (~$0.02/GB-month), metadata/jobs stay in Postgres, chunks/vectors in partitioned Postgres or a vector store.
* **Exact vs ANN vector search**: exact per workspace is perfect recall and cheap at ≤ 50 docs/workspace; HNSW indexes add memory cost but are needed for firm-wide search.
* **CPU OCR vs GPU / managed OCR**: CPU OCR is free of per-page fees and keeps data in our infrastructure; GPU nodes cut latency ~10× but cost more idle; managed OCR APIs (~$1.5/1,000 pages) are simplest but send client data to a third party.
* **Deterministic answers vs LLM**: zero per-query cost and fully testable; an LLM improves fluency at a per-query cost and needs strict citation validation (hook exists).
* **Cache**: Redis with the same key design; memory bounded by LRU + TTL; invalidation by `index_version` costs nothing extra.

## Recovery strategy
* Point-in-time recovery for Postgres (WAL archiving), versioned object storage for originals.
* All processing is re-derivable from originals: `scripts/reindex.py --reextract` rebuilds extraction and index per workspace while documents stay searchable (blue/green generations).
* Jobs survive restarts; lease-based recovery; idempotent stages.
* Migrations via Alembic run at container start (`start.sh`).
