# LLD 02 — API contracts

Base path `/api`. JSON unless noted. Auth: `Authorization: Bearer <token>` from login/register.
Interactive OpenAPI docs: `GET /docs` on a running server. Error shape: `{"detail": "<message>"}`.

Status codes used consistently: `401` not authenticated / expired, `403` not allowed in this firm or client workspace, `404` object not in the caller's workspace (no existence leak), `409` state conflict, `422` validation error.

## Auth
| Method | Path | Body | Response |
|---|---|---|---|
| POST | `/auth/register` | `{email, password(≥8), full_name}` | `201 {token, user, firms: []}` — no firm access is granted |
| POST | `/auth/login` | `{email, password}` | `{token, user, firms:[{id,name,role,is_solo}]}` |
| POST | `/auth/logout` | – | `{ok:true}`; token revoked server-side |
| GET | `/auth/me` | – | `{user, firms}` |

## Firms, members, workspaces
| Method | Path | Who | Notes |
|---|---|---|---|
| POST | `/firms` | any user | `{name, solo}` → caller becomes `owner` |
| GET | `/firms/{firm_id}` | member | firm + workspaces visible to caller |
| GET/POST | `/firms/{firm_id}/workspaces` | member / manager | create: `{name}` |
| GET | `/firms/{firm_id}/members` | owner, admin | members with role and assigned workspaces |
| PATCH | `/firms/{firm_id}/members/{user_id}` | owner, admin | `{role}`; only owner grants admin |
| DELETE | `/firms/{firm_id}/members/{user_id}` | owner, admin | owner cannot be removed |
| POST | `/firms/{firm_id}/invitations` | owner, admin | `{email, role, workspace_id?}` → `{code}` (shown once). client role requires workspace_id |
| POST | `/invitations/accept` | invited user | `{code}`; code must match caller's email |
| GET | `/workspaces/{ws}` | assigned / manager | `{id, name, firm_name, role, index_version, document_counts}` |
| GET/POST/DELETE | `/workspaces/{ws}/assignments[/{user_id}]` | owner, admin | `{user_id}` must be a firm member |
| GET | `/firms/{firm_id}/ops` | owner, admin | backlog counts, oldest queued age, cache stats (firm-scoped) |

## Documents
| Method | Path | Notes |
|---|---|---|
| POST | `/workspaces/{ws}/documents` | multipart `files[]` (+ optional `simulate` = `extraction_transient` / `indexing_transient` / `indexing_persistent`, demo only). Returns **202** immediately |
| GET | `/workspaces/{ws}/documents` | list with status, stage statuses, job attempts, errors |
| GET | `/workspaces/{ws}/documents/{id}` | + `events[]` timeline, `chunks {published, total_rows, published_generation}` |
| GET | `/workspaces/{ws}/documents/{id}/extraction[?download=true]` | full JSON ([06](06_output_schema.md)); `409` until extracted |
| GET | `/workspaces/{ws}/documents/{id}/file` | original bytes (inline, no-store) |
| GET | `/workspaces/{ws}/documents/{id}/pages/{n}/image` | PNG of page n, rotated/deskewed exactly as the bboxes |
| POST | `/workspaces/{ws}/documents/{id}/retry` | only when Failed; `409` otherwise |
| DELETE | `/workspaces/{ws}/documents/{id}` | manager or uploader; bumps index_version |

Upload response example:
```json
{"results": [
  {"filename": "01_steel_tax_invoice.pdf", "status": "accepted", "document_id": "7c1…", "job_id": "a90…", "sha256": "4be…", "error": null},
  {"filename": "copy.pdf", "status": "duplicate", "document_id": "7c1…", "error": "Identical file already uploaded as '01_steel_tax_invoice.pdf'; no duplicate record was created."},
  {"filename": "notes.txt", "status": "rejected", "error": "Unsupported file type. Upload PDF, PNG or JPEG files only."}
]}
```

## Search and chat
| Method | Path | Body | Notes |
|---|---|---|---|
| POST | `/workspaces/{ws}/search` | `{question, document_id?}` | raw ranked evidence (debug / inspection) |
| GET/POST | `/workspaces/{ws}/chats` | `{title?}` | caller's own sessions in this workspace |
| GET | `/workspaces/{ws}/chats/{sid}/messages` | – | 404 for other users' or other workspaces' sessions |
| POST | `/workspaces/{ws}/chats/{sid}/messages` | `{question, document_id?}` | answer |
| DELETE | `/workspaces/{ws}/chats/{sid}` | – | |

Answer example (abridged, real output):
```json
{"role": "assistant",
 "content": "The parties agree that for a delayed temperature-controlled shipment, a remedy request must be received within 14 calendar days after the scheduled delivery date. This specific rule overrides the standard shipment deadline in Section 01. [1]\n(Source: 02_vendor_agreement_24_pages.pdf, page 13, section 13. Schedule C: temperature-controlled shipments > 13.2 Operative requirement)\n\nA different period appears elsewhere: \"…within 30 calendar days after scheduled delivery.\" [2] …",
 "payload": {
   "found": true, "mode": "extractive",
   "citations": [{"n": 1, "document_id": "…", "filename": "02_vendor_agreement_24_pages.pdf", "page": 13,
                  "bbox": [0.084, 0.27, 0.93, 0.33], "section": "13. Schedule C: … > 13.2 Operative requirement",
                  "text": "The parties agree that …", "context": "<neighbouring paragraphs>", "kind": "paragraph", "score": 0.97}],
   "meta": {"cache": "MISS", "cache_key": "3f9a…", "index_version": 7, "retrieval_config": "hybrid-v1|BAAI/bge-small-en-v1.5",
            "document_filter": null, "latency_ms": 241.5}}}
```
No-answer: `content = "Not found in the indexed documents."`, `found = false`, `citations = []`.

## System
`GET /api/health` (DB check), `GET /api/config` (public limits, whether fault injection / LLM are enabled).
