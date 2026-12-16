# LLD 11 — Error handling

| Situation | Where | Result for the user |
|---|---|---|
| Wrong password / expired or revoked token | auth | 401; UI returns to login |
| Not a member / not assigned / other firm | access.py | 403 "You do not have access to this client workspace" |
| Document / chat session / citation from another workspace | access.py, chat.py | 404 |
| Unsupported type, extension mismatch, empty, oversized, quota reached, duplicate | upload | 202 with per-file `rejected` / `duplicate` + reason; other files in the batch proceed |
| > 20 files in one request | upload | 400 |
| Damaged / encrypted / too many pages / undecodable image | worker | Failed, stage `extraction`, readable reason, not retried |
| OCR or embedding model unavailable | worker | OCR: transient → retries → Failed(extraction). Embeddings: indexing continues keyword-only (logged), config string in cache key changes |
| Worker crash | worker / reaper | job re-queued after lease expiry |
| DB unavailable | API | `/api/health` 503; requests 500 with generic message; worker loop backs off 5 s and continues |
| Retry on a non-failed document | API | 409 |
| Extraction requested before it exists | API | 409 with current status |
| Page out of range / unrenderable | API | 404 / 422 |
| Optional LLM slow or failing | answer.py | timeout (20 s) → extractive answer returned, `llm_error` noted in payload |
| Unhandled exception | main.py | 500 `{"detail": "Internal server error"}`; stack trace only in server logs |
| Evidence too weak | answer.py | "Not found in the indexed documents." |
