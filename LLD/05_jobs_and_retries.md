# LLD 05 — Upload validation, deduplication, jobs, retries and recovery

Code: `services/documents.py`, `services/jobs.py`, `services/indexing.py`, `worker.py`. Tests: `tests/test_processing.py`.

## Upload (synchronous part, returns 202)
1. Batch ≤ `MAX_FILES_PER_BATCH` (20). Per file:
2. Reject empty files and files > `MAX_UPLOAD_MB` (25 MB).
3. Detect type from **magic bytes** (`%PDF-`, PNG signature, `FF D8 FF`); extension must agree.
4. `sha256(bytes)`; if `(workspace_id, sha256)` exists → `duplicate`, return existing id, create nothing.
5. Workspace quota: ≤ 50 PDFs (`MAX_PDFS_PER_WORKSPACE`) and ≤ 100 images.
6. One transaction: insert `documents` + `document_files` + `jobs` (+ `job_events: queued`). The unique constraint turns concurrent identical uploads into `duplicate`.
Page count (≤ 60), decoding, pixel limits (40 MP) and readability are checked in the worker → a clear `Failed (extraction)` reason.

**Dedup rule:** identity = content hash per workspace. Same bytes under another name → duplicate. Same name with different bytes → new document. A PNG and a JPEG of the same page are different bytes → different documents (by design, as the fixture README asks).

## Claiming (fair scheduling)
```sql
WITH running AS (SELECT firm_id, count(*) n FROM jobs WHERE status='processing' GROUP BY firm_id)
SELECT j.id FROM jobs j LEFT JOIN running r ON r.firm_id = j.firm_id
WHERE j.status='queued' AND j.next_run_at <= now() AND COALESCE(r.n,0) < :per_firm_cap
ORDER BY COALESCE(r.n,0), j.next_run_at, j.created_at
LIMIT 1 FOR UPDATE OF j SKIP LOCKED
```
A firm can have at most `MAX_RUNNING_JOBS_PER_FIRM` jobs running; firms with fewer running jobs are served first. OCR calls are additionally serialised per worker process (`OCR_CONCURRENCY`).

## Processing
```
extraction (skipped if extraction_status = done)  -> extractions row (merge = idempotent)
indexing: delete unpublished generations -> write new generation in batches of 100 (each committed)
          -> ONE transaction: published_generation = new, status = ready, workspaces.index_version += 1,
             delete old generation
```
A heartbeat thread updates `jobs.heartbeat_at` every 15 s.

## Errors and retries
| Error | Class | Behaviour |
|---|---|---|
| Damaged / encrypted / empty / too many pages / undecodable image | `UnreadableDocument` (permanent) | Failed immediately, attempts = 1, stage = extraction |
| OCR engine unavailable/failing, simulated fault, DB hiccup, unexpected exception | transient | re-queued with backoff `JOB_BACKOFF_SECONDS × 2^(attempt-1)`; after `JOB_MAX_ATTEMPTS` (3) → Failed |
| Worker crash / container restart mid-job | lease expiry | `recover_stale` (at worker start and every lease/3 s) re-queues jobs whose heartbeat is older than `JOB_LEASE_SECONDS` (90 s); counts as an attempt |

No infinite loop: attempts are bounded; a Failed job only runs again after an explicit `POST /retry`, which resets attempts and resumes at the failed stage (extraction output is reused).

**Idempotency after partial output:** a crash during indexing leaves chunk rows of an unpublished generation. They are invisible to search (`generation != published_generation`) and are deleted at the start of the next attempt, so a retry never duplicates chunks. Verified by `test_e14_transient_indexing_failure_after_partial_write_retries_idempotently` and evaluation E14 (published chunks == chunk rows after retry).

## What survives a restart
Everything that matters is in PostgreSQL: users, sessions, firms, files, jobs (with attempts and next_run_at), extraction output, chunks, chat history. In-memory only: the search cache and rendered-page cache (both safe to lose).

## Demo fault injection (`ENABLE_FAULT_INJECTION=true`)
Upload form field `simulate`: `extraction_transient` (fails once before extraction), `indexing_transient` (fails once after the first 100 chunks are written), `indexing_persistent` (fails 3 times → Failed → manual Retry succeeds).
