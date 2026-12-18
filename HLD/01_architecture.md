# HLD 01 — Architecture

## Deployed prototype (what runs today)
One container image with two roles (API, worker) plus one PostgreSQL database with the pgvector extension. On single-service free hosting both roles run in one container (`ROLE=all`); with Docker Compose they run as separate services. The submitted live demo runs these same two roles against a managed Neon PostgreSQL (pgvector), exposed over HTTPS through a Cloudflare tunnel; see docs/DEPLOYMENT.md.

```mermaid
flowchart LR
  subgraph Browser
    UI[React SPA<br/>session token per tab]
  end
  subgraph App["Container image (CPU only)"]
    API[FastAPI API<br/>auth, access checks, upload,<br/>search + answer, cache, page renderer]
    WK[Worker process<br/>claim -> extract -> index -> publish<br/>RapidOCR + bge-small (ONNX)]
  end
  subgraph PG["PostgreSQL 16 + pgvector"]
    T[(tenants: users, firms,<br/>members, workspaces, assignments)]
    D[(documents + original files<br/>extractions JSONB)]
    Q[(jobs + job_events<br/>= persistent queue)]
    X[(chunks: tsvector + vector(384)<br/>generation-published)]
    CH[(chat sessions / messages)]
  end
  UI -- HTTPS /api --> API
  API --> T & D & Q & X & CH
  WK -- SKIP LOCKED claim --> Q
  WK --> D & X
```

## Tenant boundaries
```mermaid
flowchart TB
  subgraph FirmA["Firm A (tenant)"]
    direction LR
    subgraph WJ["Client workspace: Juniper"]
      DJ[documents, chunks, chats]
    end
    subgraph WM["Client workspace: Meridian"]
      DM[documents, chunks, chats]
    end
  end
  subgraph FirmB["Firm B (tenant)"]
    WH["Client workspace: Harbor"]
  end
  O[Owner/Admin A] --> WJ & WM
  P[Accountant assigned to Juniper] --> WJ
  C[Client user of Juniper] --> WJ
  U[Unassigned accountant A] -.403.-> WJ
  HB[Owner B] --> WH
  HB -.403.-> WJ
```
Every row carries `firm_id` and `workspace_id`; every request resolves `(user → firm membership → role or workspace assignment)` before touching data; documents, chunks, chat sessions, cache entries and citation links are only reachable through that workspace. Details: [LLD 03](../LLD/03_access_control.md).

## Components and responsibilities
| Component | Responsibility | Scales by |
|---|---|---|
| React SPA | Login, firm/client switcher (active firm & client always shown), upload, status, inspection, chat, citations, members | static files / CDN |
| API (FastAPI) | Auth, authorisation, upload validation + dedup + enqueue (returns 202), status, extraction JSON, page rendering, search + answer, cache | stateless replicas |
| Worker | Fair job claiming, extraction (native / OCR / mixed), indexing, atomic publish, retries, heartbeat, stale-job recovery | more processes (CPU-bound) |
| PostgreSQL | System of record: tenants, files (prototype), jobs, extraction JSON, FTS index, vectors, chat | vertical + read replicas; partitioning in production |

## Data flows
1. **Upload** — API authorises, validates (type by magic bytes, size, quota), hashes, deduplicates per workspace, stores file + document + job in one transaction, returns IDs immediately.
2. **Extraction** — worker claims the job, reads the file, decides per page: native text, OCR, or OCR of image regions only; builds layout, tables, parties, invoice data, reconciliation and review flags; stores JSON.
3. **Indexing** — clause/row chunks with section paths and context; embeddings; written as a new generation; one transaction publishes it, marks the document Ready and bumps the workspace `index_version`.
4. **Chat** — API authorises, checks the cache (key includes firm, workspace, filter, index version, model), otherwise retrieves from Ready documents only, composes an evidence-grounded answer with citations, stores the Q/A in the user's private session.
5. **Evidence** — clicking a citation renders the original page (authorised) and highlights the bbox, with section and surrounding context.

Sequence diagrams: [LLD 10](../LLD/10_sequences.md).

## Storage and indexing decisions (prototype)
| Decision | Why | Trade-off |
|---|---|---|
| Files in Postgres `bytea` | Free hosts have ephemeral disks; one managed DB keeps everything durable | DB size/cost grows; production moves files to object storage |
| Jobs in Postgres | Transactional with the document row; survives restarts; no extra service | Polling; fine to thousands of jobs/min, then a broker |
| FTS (tsvector GIN) + pgvector in the same DB | Hybrid search with tenant filters in one SQL statement; atomic publish with the data | Vector search is exact (no ANN index) per workspace — fine at ≤50 docs/workspace; production adds HNSW per partition |
| Extraction JSON in JSONB | Complete, inspectable, exportable | Large rows for long registers (still < 1 MB) |
| Deterministic answer composer | No paid API, no hallucinated GSTINs, testable | Less fluent; optional LLM hook rephrases from the same citations |
| In-process cache | Simple; correctness guaranteed by key design | Not shared across API replicas (Redis in production) |
