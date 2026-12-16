# LLD 04 — Document and job state machine

User-facing document status (`documents.status`) and job status (`jobs.status`) move together; each stage has its own status so a failure can be attributed to **extraction** or **indexing** (`documents.error_stage`).

```mermaid
stateDiagram-v2
    [*] --> Queued: upload validated + stored (202)
    Queued --> Processing: worker claims (SKIP LOCKED, per-firm cap)
    Processing --> Ready: extraction done AND index generation published
    Processing --> Queued: transient error, attempts < max (backoff 5s, 10s, 20s…)
    Processing --> Failed: permanent error (unreadable file) OR attempts = max
    Processing --> Queued: heartbeat stale > JOB_LEASE_SECONDS (worker died)
    Failed --> Queued: POST /retry (attempts reset, resumes at failed stage)
    Ready --> [*]
```

| Field | Values |
|---|---|
| `documents.status` | queued, processing, ready, failed |
| `documents.extraction_status` | pending, running, done, failed |
| `documents.index_status` | pending, running, done, failed |
| `jobs.status` | queued, processing, done, failed |

Only `ready` documents with a published generation are searchable. A document that is processing or failed never contributes evidence; previously Ready documents stay searchable throughout.
