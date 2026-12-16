# LLD 10 — Sequence diagrams

## Upload → extraction → indexing → searchable
```mermaid
sequenceDiagram
    actor U as User (browser)
    participant API as FastAPI
    participant DB as PostgreSQL
    participant W as Worker
    U->>API: POST /workspaces/{ws}/documents (files)
    API->>DB: auth session, firm membership, assignment
    API->>API: size, magic bytes, sha256
    API->>DB: dedup lookup (workspace_id, sha256)
    API->>DB: INSERT document + file + job(queued) + event (1 tx)
    API-->>U: 202 {document_id, job_id, status: accepted|duplicate|rejected}
    loop poll every 2.5 s
        U->>API: GET /documents (status, stages)
    end
    W->>DB: claim job (SKIP LOCKED, per-firm cap) -> processing
    W->>DB: read original bytes
    W->>W: native text / OCR / layout / parties / invoice
    W->>DB: UPSERT extractions; extraction_status=done
    W->>DB: delete unpublished chunks; INSERT chunks gen N (batches)
    W->>DB: TX: published_generation=N, status=ready, index_version+1, delete gen<N
    Note over W,DB: heartbeat every 15 s; failure -> retry w/ backoff or Failed(stage)
    U->>API: GET /documents -> Ready, searchable
```

## Question → retrieval → cited answer
```mermaid
sequenceDiagram
    actor U as User
    participant API as FastAPI (chat router)
    participant C as Cache (LRU+TTL)
    participant S as Search/Answer
    participant DB as PostgreSQL (FTS + pgvector)
    U->>API: POST /workspaces/{ws}/chats/{sid}/messages {question, document_id?}
    API->>DB: authorise user for ws; session belongs to user+ws; doc filter in ws
    API->>DB: SELECT workspaces.index_version
    API->>C: get(sha256(firm|ws|norm q|filter|version|config))
    alt HIT
        C-->>API: answer + citations
    else MISS
        API->>S: answer_question
        S->>DB: FTS candidates + vector candidates (Ready, published, this firm+ws)
        S->>DB: IDF counts, concept flags; parties / invoice fields when structured
        S-->>API: answer, citations (doc, page, bbox, section, context)
        API->>C: put(key, result)
    end
    API->>DB: INSERT user + assistant messages (payload: citations, meta)
    API-->>U: answer, citations, meta {cache, index_version, latency_ms}
    U->>API: click citation -> GET /documents/{id}/pages/{p}/image (authorised)
    API-->>U: PNG; UI draws bbox highlight + section + context
```
