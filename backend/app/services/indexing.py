"""Clause-level chunking and atomic index publication. LLD/08_search_and_cache.md.

Chunk = one retrieval unit: a paragraph / clause (split at ~700 chars on sentence
boundaries), one table row (rendered as "Header: value; ..."), or a handwritten annotation.
Each chunk keeps its section path ("13. Schedule C ... > 13.2 Operative requirement"), a short
surrounding *context* (neighbouring paragraphs / rows) for display, its page and bbox.

Atomic publication ("blue/green per document"):
1. delete leftovers of earlier unpublished attempts,
2. write the new generation's chunks in batches (may be interrupted -> partial rows exist but
   are invisible, because search only reads chunk.generation == document.published_generation),
3. one transaction flips documents.published_generation, sets status=ready and bumps
   workspaces.index_version (cache invalidation), then removes the old generation.
Retrying after a crash at any step is therefore idempotent and never shows a partial index.
"""
from __future__ import annotations

import re

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from ..models import Chunk, Document, Extraction
from . import embeddings
from .jobs import TransientJobError, utcnow

MAX_CHUNK_CHARS = 700
PAGE_FOOTER_RE = re.compile(r"^page\s+\d+\s+(of\s+\d+)?$", re.I)
BATCH = 100


def _split_long(text_: str) -> list[str]:
    if len(text_) <= MAX_CHUNK_CHARS:
        return [text_]
    sentences = re.split(r"(?<=[.;:])\s+(?=[A-Z0-9(])", text_)
    out, cur = [], ""
    for s in sentences:
        if cur and len(cur) + len(s) + 1 > MAX_CHUNK_CHARS:
            out.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}".strip()
    if cur:
        out.append(cur)
    return out


def _row_text(header: list[str], cells: list[str], has_header: bool) -> str:
    if has_header:
        return "; ".join(f"{h}: {c}" for h, c in zip(header, cells) if c)
    return " | ".join(c for c in cells if c)


def build_chunks(extraction: dict) -> list[dict]:
    chunks: list[dict] = []
    stack: list[tuple[int, str]] = []
    for page in extraction["pages"]:
        pn = page["page_number"]
        tables = {t["id"]: t for t in page["tables"]}
        repeated = {l["id"] for l in page["lines"] if l.get("repeated")}
        blocks = [b for b in page["blocks"] if not (b.get("line_ids") and set(b["line_ids"]) <= repeated)]
        para_idx = [i for i, b in enumerate(blocks) if b["type"] == "paragraph"]
        for bi, b in enumerate(blocks):
            if b["type"] == "heading":
                level = b.get("level") or 1
                while stack and stack[-1][0] >= level:
                    stack.pop()
                stack.append((level, b["text"].strip()))
                continue
            section = " > ".join(t for _, t in stack)
            if b["type"] == "paragraph":
                body = b["text"].replace("[illegible]", "").strip()
                if len(body) < 3 or PAGE_FOOTER_RE.match(body):
                    continue
                pos = para_idx.index(bi)
                neighbours = [blocks[i]["text"] for i in para_idx[max(0, pos - 2): pos + 3]]
                context = "\n".join(neighbours)[:1500]
                kind = "annotation" if b.get("kind") == "annotation" else "paragraph"
                for piece in _split_long(body):
                    label = "Handwritten annotation: " if kind == "annotation" else ""
                    chunks.append({
                        "page_number": pn, "kind": kind, "section": section,
                        "text": label + piece, "context": context, "bbox": b["bbox"],
                        "anchor_ids": b.get("line_ids", []),
                    })
            elif b["type"] == "table":
                t = tables[b["table_id"]]
                rows = t["rows"]
                header_line = " | ".join(t["header"])
                for ri, r in enumerate(rows):
                    body = _row_text(t["header"], r["cells"], t["has_header"])
                    if not body:
                        continue
                    near = [" | ".join(x["cells"]) for x in rows[max(0, ri - 1): ri + 2]]
                    chunks.append({
                        "page_number": pn, "kind": "table_row", "section": section,
                        "text": body, "context": f"Table columns: {header_line}\n" + "\n".join(near),
                        "bbox": r["bbox"], "anchor_ids": [r["id"]],
                    })
    # contextual header: lets "the timber invoice" or "the lease" find chunks of that document
    stem = re.sub(r"[_\-.]+", " ", re.sub(r"\.(pdf|png|jpe?g)$", "", extraction.get("filename", ""), flags=re.I))
    stem = re.sub(r"\b\d+\b", " ", stem)
    supplier = next((p["name"] for p in extraction.get("parties", []) if p["role"] == "supplier"), "")
    doc_header = " ".join(x for x in [stem, (extraction.get("doc_type") or "").replace("_", " "), supplier] if x).strip()
    for i, c in enumerate(chunks):
        c["ordinal"] = i
        c["search_text"] = "\n".join(x for x in [f"[{doc_header}]", c["section"], c["text"]] if x)
    return chunks


def index_document(db: Session, doc: Document, fault: bool = False) -> int:
    """Build and publish the searchable index for one document. Returns chunk count."""
    extraction = db.get(Extraction, doc.id)
    if extraction is None:
        raise TransientJobError("extraction output missing; extraction must run first")

    # 1. clean up unpublished leftovers from interrupted attempts (idempotent retry)
    keep = doc.published_generation if doc.published_generation is not None else -1
    db.execute(delete(Chunk).where(Chunk.document_id == doc.id, Chunk.generation != keep))
    db.commit()
    generation = (db.execute(select(func.max(Chunk.generation)).where(Chunk.document_id == doc.id)).scalar() or 0) + 1
    generation = max(generation, (doc.published_generation or 0) + 1)

    chunks = build_chunks(extraction.data)
    vectors = embeddings.embed_passages([c["search_text"] for c in chunks]) if chunks else []

    # 2. write in batches (each committed: a crash here leaves partial, *unpublished* rows)
    for start in range(0, len(chunks), BATCH):
        for j, c in enumerate(chunks[start:start + BATCH], start):
            db.add(Chunk(
                firm_id=doc.firm_id, workspace_id=doc.workspace_id, document_id=doc.id,
                generation=generation, ordinal=c["ordinal"], page_number=c["page_number"],
                kind=c["kind"], section=c["section"], text=c["text"], context=c["context"],
                bbox=c["bbox"], anchor_ids=c["anchor_ids"], search_text=c["search_text"],
                embedding=vectors[j] if vectors else None,
            ))
        db.commit()
        if fault:
            raise TransientJobError(
                f"simulated indexing failure after writing {min(start + BATCH, len(chunks))}/{len(chunks)} chunks (partial output left unpublished)"
            )

    # 3. atomic publish
    doc.published_generation = generation
    doc.index_status = "done"
    doc.status = "ready"
    doc.ready_at = utcnow()
    doc.error_stage = None
    doc.error_message = None
    db.execute(text("UPDATE workspaces SET index_version = index_version + 1 WHERE id = :id"), {"id": doc.workspace_id})
    db.execute(delete(Chunk).where(Chunk.document_id == doc.id, Chunk.generation != generation))
    return len(chunks)
