# Low-Level Design (LLD)

Describes the code as implemented in this repository.

| # | Document | Contents |
|---|---|---|
| 01 | [Data model](01_data_model.md) | ER diagram, tables, constraints, indexes |
| 02 | [API contracts](02_api_contracts.md) | Endpoints, request/response examples, status codes |
| 03 | [Access control](03_access_control.md) | Authentication, role/permission matrix, firm + client checks |
| 04 | [State machine](04_state_machine.md) | Document and job states |
| 05 | [Jobs, retries, dedup](05_jobs_and_retries.md) | Upload validation, dedup, fair claiming, retries, recovery, idempotency |
| 06 | [Output schema](06_output_schema.md) | Extraction JSON (export) with anchors |
| 07 | [Extraction pipeline](07_extraction_pipeline.md) | Native / OCR / mixed paths, layout, parties, invoices, reconciliation |
| 08 | [Search and cache](08_search_and_cache.md) | Chunking, citation mapping, ranking, cache key and invalidation |
| 09 | [Answering](09_answering.md) | Role answers, clause answers, conflicts, no-answer, optional LLM |
| 10 | [Sequences](10_sequences.md) | Upload-to-search and chat sequence diagrams |
| 11 | [Error handling](11_error_handling.md) | Failure cases and responses |
