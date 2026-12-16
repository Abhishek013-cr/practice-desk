"""Re-run extraction and/or indexing for Ready documents after a pipeline upgrade.

    python -m scripts.reindex [--reextract] [--workspace <uuid>]

Documents stay Ready and searchable on their current index generation while the new one is
built; `index_document` then swaps generations atomically and bumps the workspace
index_version (so cached answers are invalidated).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import SessionLocal  # noqa: E402
from app.extraction.pipeline import extract_document  # noqa: E402
from app.models import Document, DocumentFile, Extraction  # noqa: E402
from app.services.indexing import index_document  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reextract", action="store_true", help="also re-run extraction (OCR) before indexing")
    ap.add_argument("--workspace", help="limit to one workspace id")
    args = ap.parse_args()
    db = SessionLocal()
    q = select(Document).where(Document.status == "ready").order_by(Document.created_at)
    if args.workspace:
        q = q.where(Document.workspace_id == args.workspace)
    for doc in db.execute(q).scalars().all():
        if args.reextract:
            data = db.get(DocumentFile, doc.id).data
            result = extract_document(data, doc.content_type, str(doc.id), doc.filename)
            db.merge(Extraction(document_id=doc.id, data=result))
            doc.doc_type = result["doc_type"]
            doc.page_count = result["page_count"]
            db.commit()
        n = index_document(db, doc)
        db.commit()
        print(f"{doc.filename}: {n} chunks, generation {doc.published_generation}")
    db.close()


if __name__ == "__main__":
    main()
