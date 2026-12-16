# LLD 01 — Data model

Source of truth: `backend/app/models.py`, migration `backend/migrations/versions/0001_initial_schema.py`.
Every tenant-owned row carries `firm_id` (and `workspace_id` where it belongs to a client), so every query can be filtered by the caller's authorised tenant.

```mermaid
erDiagram
    users ||--o{ auth_sessions : has
    users ||--o{ firm_members : "member of"
    firms ||--o{ firm_members : has
    firms ||--o{ workspaces : "client workspaces"
    firms ||--o{ invitations : issues
    workspaces ||--o{ workspace_assignments : "assigned users"
    users ||--o{ workspace_assignments : ""
    workspaces ||--o{ documents : contains
    documents ||--|| document_files : "original bytes"
    documents ||--o| extractions : "structured JSON"
    documents ||--o{ chunks : "searchable units"
    documents ||--|| jobs : "processing job"
    jobs ||--o{ job_events : "audit trail"
    workspaces ||--o{ chat_sessions : ""
    users ||--o{ chat_sessions : owns
    chat_sessions ||--o{ chat_messages : ""
```

| Table | Key columns | Notes |
|---|---|---|
| `users` | id, email (unique, lower-case), password_hash (bcrypt) | No firm access by itself |
| `auth_sessions` | token_hash (sha256, unique), expires_at, revoked_at | Opaque bearer tokens; logout sets revoked_at |
| `firms` | id, name, is_solo, created_by | The tenant |
| `firm_members` | (firm_id, user_id) unique, role ∈ owner/admin/accountant/client | Only path to a firm |
| `workspaces` | firm_id, name, **index_version** | index_version is bumped whenever the searchable set changes (cache key input) |
| `workspace_assignments` | (workspace_id, user_id) unique, firm_id | Grants accountants / client users access to one client |
| `invitations` | firm_id, email, role, workspace_id?, code_hash, expires_at, accepted_at | Code shown once; bound to the invited email |
| `documents` | firm_id, workspace_id, filename, content_type, size_bytes, **sha256**, status, extraction_status, index_status, error_stage, error_message, page_count, doc_type, **published_generation**, fault_plan | `UNIQUE(workspace_id, sha256)` = exact-byte dedup |
| `document_files` | document_id PK, data (bytea) | Original file; survives restarts |
| `extractions` | document_id PK, data (JSONB) | Full output, schema in [06_output_schema.md](06_output_schema.md) |
| `chunks` | firm_id, workspace_id, document_id, **generation**, page_number, kind, section, text, context, bbox, anchor_ids, search_text, tsv (generated tsvector, GIN), embedding vector(384) | Only `generation = documents.published_generation` is searchable |
| `jobs` | document_id (unique), firm_id, status, attempts, max_attempts, next_run_at, locked_by, heartbeat_at, last_error, error_stage | Persistent queue, one job per document, reused by retries |
| `job_events` | job_id, document_id, at, event, detail | queued / processing / extracted / extraction_reused / retry_scheduled / failed / recovered / manual_retry / ready / indexed |
| `chat_sessions` | firm_id, workspace_id, user_id, title | Private to one user and one workspace |
| `chat_messages` | session_id, role, content, payload (citations, mode, meta incl. cache HIT/MISS) | |

Indexes: `ix_chunks_tsv` (GIN), `ix_chunks_doc_gen`, `ix_jobs_claim (status, next_run_at)`, foreign-key indexes on firm/workspace ids.
