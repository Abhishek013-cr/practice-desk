"""Upload validation, persistence and exact-byte deduplication. LLD/05_jobs_and_retries.md.

Input limits (configurable, see README "Input limits"):
* types: PDF, PNG, JPEG - detected from the file's magic bytes, not the client's header;
* size: 1 byte .. MAX_UPLOAD_MB per file; MAX_FILES_PER_BATCH files per request;
* MAX_PDFS_PER_WORKSPACE PDFs (50) and MAX_IMAGES_PER_WORKSPACE images per client workspace;
* page/pixel limits and readability are checked by the worker (fails the job with a reason).

Deduplication: SHA-256 of the exact bytes, unique per workspace (database constraint).
Same bytes again -> the existing document is returned, nothing new is queued or indexed.
Same filename, different bytes -> a new document (identity is the content hash, not the name).
"""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Document, DocumentFile
from . import jobs as jobq

MAGIC = [
    (b"%PDF-", "application/pdf", {".pdf"}),
    (b"\x89PNG\r\n\x1a\n", "image/png", {".png"}),
    (b"\xff\xd8\xff", "image/jpeg", {".jpg", ".jpeg"}),
]
FAULTS = {
    "extraction_transient": {"stage": "extraction", "remaining": 1},
    "indexing_transient": {"stage": "indexing", "remaining": 1},
    "indexing_persistent": {"stage": "indexing", "remaining": settings.job_max_attempts},
}


@dataclass
class UploadResult:
    filename: str
    status: str  # accepted | duplicate | rejected
    document_id: str | None = None
    job_id: str | None = None
    error: str | None = None
    sha256: str | None = None

    def to_dict(self):
        return self.__dict__


def safe_filename(name: str) -> str:
    base = os.path.basename((name or "upload").replace("\\", "/"))
    base = re.sub(r"[\x00-\x1f<>:\"|?*]", "_", base).strip(" .") or "upload"
    return base[:200]


def sniff(data: bytes, filename: str) -> tuple[str | None, str | None]:
    ext = os.path.splitext(filename.lower())[1]
    for magic, ctype, exts in MAGIC:
        if data.startswith(magic):
            if ext not in exts:
                return None, f"File content is {ctype} but the extension is '{ext or 'none'}'."
            return ctype, None
    return None, "Unsupported file type. Upload PDF, PNG or JPEG files only."


def store_upload(db: Session, *, firm_id, workspace_id, user_id, filename: str, data: bytes, simulate: str | None = None) -> UploadResult:
    filename = safe_filename(filename)
    if not data:
        return UploadResult(filename, "rejected", error="The file is empty.")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        return UploadResult(filename, "rejected", error=f"File is larger than the {settings.max_upload_mb} MB limit.")
    ctype, err = sniff(data, filename)
    if err:
        return UploadResult(filename, "rejected", error=err)
    digest = hashlib.sha256(data).hexdigest()

    existing = db.execute(select(Document).where(Document.workspace_id == workspace_id, Document.sha256 == digest)).scalar_one_or_none()
    if existing:
        return UploadResult(filename, "duplicate", document_id=str(existing.id), sha256=digest,
                            error=f"Identical file already uploaded as '{existing.filename}'; no duplicate record was created.")

    is_pdf = ctype == "application/pdf"
    count = db.execute(select(func.count()).select_from(Document).where(
        Document.workspace_id == workspace_id, (Document.content_type == "application/pdf") if is_pdf else (Document.content_type != "application/pdf")
    )).scalar()
    limit = settings.max_pdfs_per_workspace if is_pdf else settings.max_images_per_workspace
    if count >= limit:
        return UploadResult(filename, "rejected", error=f"This workspace already has {count} {'PDFs' if is_pdf else 'images'} (limit {limit}).")

    fault = FAULTS.get(simulate) if (simulate and settings.enable_fault_injection) else None
    doc = Document(firm_id=firm_id, workspace_id=workspace_id, filename=filename, content_type=ctype, size_bytes=len(data),
                   sha256=digest, uploaded_by=user_id, status="queued", fault_plan=dict(fault) if fault else None)
    try:
        db.add(doc)
        db.flush()  # unique (workspace_id, sha256) protects against concurrent duplicate uploads
        db.add(DocumentFile(document_id=doc.id, data=data))
        job = jobq.enqueue(db, doc)
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.execute(select(Document).where(Document.workspace_id == workspace_id, Document.sha256 == digest)).scalar_one()
        return UploadResult(filename, "duplicate", document_id=str(existing.id), sha256=digest,
                            error="Identical file uploaded concurrently; no duplicate record was created.")
    return UploadResult(filename, "accepted", document_id=str(doc.id), job_id=str(job.id), sha256=digest)
