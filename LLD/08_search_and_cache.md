# LLD 08 — Chunking, citation mapping, search ranking and cache

Code: `services/indexing.py`, `services/search.py`, `services/cache.py`, `routers/chat.py`.

## Chunks (retrieval units)
| Kind | Unit | Displayed context |
|---|---|---|
| `paragraph` | one paragraph / clause; split at sentence boundaries above 700 chars | 2 paragraphs before + 2 after (≤ 1500 chars) |
| `table_row` | one row, rendered `Header: value; Header: value…` | table header + previous / next row |
| `annotation` | one handwritten note, prefixed "Handwritten annotation:" | neighbouring paragraphs |

Each chunk stores `section` (heading path, e.g. `13. Schedule C: temperature-controlled shipments > 13.2 Operative requirement`), `page_number`, `bbox`, `anchor_ids` (line / row ids from the extraction) and `search_text = [document header] + section + text`. The document header (file-name words, document type, supplier) lets "the timber invoice" reach that document's chunks. Repeated page headers/footers are indexed once. A 24-page agreement becomes ~240 clause-sized chunks; the whole agreement is never sent as context.

## Citation mapping
`citation = {n, document_id, filename, page, bbox, section, text, context, kind, score}` taken from the chunk (or, for structured answers, from the field's anchor). The UI opens `GET …/documents/{document_id}/pages/{page}/image` (authorised like every document URL) and draws `bbox` on it; "Open original file" fetches `…/file`.

## Ranking (hybrid)
1. **Concepts** = question words minus stop/framing words; document identifiers (`MVW-0514`, GSTIN-shaped tokens) kept whole; a few domain synonyms for presence tests (claim ⇄ remedy/request, supplied ⇄ supplier/seller/vendor, shoes ⇄ footwear/boots…).
2. **Candidates** = top 40 by `ts_rank_cd` on an OR query of concepts ∪ top 40 by pgvector cosine distance (bge-small-en-v1.5 query embedding). Both restricted to the authorised firm + workspace, Ready documents, published generation, optional document filter.
3. **Score** per candidate:
   * `coverage = Σ idf(c) for concepts present / Σ idf(c)`, idf over the workspace's searchable chunks (a specific word that appears nowhere keeps maximum weight and drags coverage down);
   * `semantic = clamp((cosine − 0.55) / 0.30, 0, 1)`;
   * `score = 0.6·coverage + 0.4·semantic` (coverage only if embeddings are unavailable);
   * evidence that matches an identifier from the question ranks first.
4. **Answerability** (`answer.py`): best score ≥ 0.45 and coverage ≥ 0.34, and the evidence must cover the question's *predicate* words (not only capitalised names such as "Bluefen Logistics" and not only words that merely name the document) — otherwise "Not found in the indexed documents."

## Cache (reuse on the search path)
* **What is reused:** the prepared result of retrieval + answer composition + cited-context assembly for one question.
* **Key:** `sha256(firm_id | workspace_id | normalised question | document filter or * | workspaces.index_version | retrieval config)`; retrieval config = `RETRIEVAL_VERSION | embedding model` (or `keyword-only`).
* **Scope:** authorisation (`workspace_context`, document filter check) runs before the cache is touched; firm and workspace ids are inside the key, so another tenant can never hit the entry.
* **Limits:** LRU `CACHE_MAX_ENTRIES` (256) + TTL `CACHE_TTL_SECONDS` (900 s).
* **Invalidation / bypass:** publishing or deleting a document bumps `index_version` in the same transaction → new key → MISS with fresh evidence; when a newer version is first seen, older entries of that workspace are purged; a different filter, model or algorithm version is a different key. Stale evidence after a document becomes searchable is therefore impossible.
* **Visibility:** every answer carries `meta.cache = HIT | MISS`, `cache_key` prefix, `index_version`, `latency_ms`; the UI shows a badge; the API logs `cache=HIT/MISS` per query; managers see hit/miss/purge counters on the ops panel.
* Per-process memory in the prototype; production uses Redis with the same key (see HLD).
