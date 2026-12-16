"""Document upload, status, extraction inspection, original-file/page access, retry, delete.

Every route resolves the workspace through `workspace_context` (firm membership + assignment)
and then the document through `document_in_workspace` (document.workspace_id must match).
"""
from __future__ import annotations

import io
import uuid

from cachetools import LRUCache

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse, Response
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from ..access import MANAGER_ROLES, WorkspaceContext, document_in_workspace, workspace_context
from ..config import settings
from ..db import get_db
from ..models import Chunk, Document, DocumentFile, Extraction, Job, JobEvent
from ..services import jobs as jobq
from ..services.documents import store_upload

router = APIRouter(prefix="/api/workspaces/{workspace_id}/documents", tags=["documents"])


def doc_out(d: Document, job: Job | None = None) -> dict:
    return {
        "id": str(d.id), "filename": d.filename, "content_type": d.content_type, "size_bytes": d.size_bytes,
        "sha256": d.sha256, "status": d.status, "extraction_status": d.extraction_status, "index_status": d.index_status,
        "error_stage": d.error_stage, "error_message": d.error_message, "page_count": d.page_count, "doc_type": d.doc_type,
        "created_at": d.created_at.isoformat(), "ready_at": d.ready_at.isoformat() if d.ready_at else None,
        "searchable": d.status == "ready" and d.published_generation is not None,
        "simulated_fault": d.fault_plan,
        "job": {"status": job.status, "attempts": job.attempts, "max_attempts": job.max_attempts,
                "next_run_at": job.next_run_at.isoformat(), "last_error": job.last_error} if job else None,
    }


@router.post("", status_code=202)
async def upload(files: list[UploadFile] = File(...), simulate: str | None = Form(default=None),
                 ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    if len(files) > settings.max_files_per_batch:
        raise HTTPException(400, f"At most {settings.max_files_per_batch} files per upload batch")
    results = []
    for f in files:
        data = await f.read(settings.max_upload_mb * 1024 * 1024 + 1)
        results.append(store_upload(db, firm_id=ctx.firm.id, workspace_id=ctx.workspace.id, user_id=ctx.user.id,
                                    filename=f.filename or "upload", data=data, simulate=simulate).to_dict())
    return {"results": results}


@router.get("")
def list_documents(ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    rows = db.execute(select(Document, Job).outerjoin(Job, Job.document_id == Document.id)
                      .where(Document.workspace_id == ctx.workspace.id, Document.firm_id == ctx.firm.id)
                      .order_by(Document.created_at.desc())).all()
    return [doc_out(d, j) for d, j in rows]


@router.get("/{document_id}")
def get_document(document_id: uuid.UUID, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    d = document_in_workspace(db, ctx, document_id)
    job = db.execute(select(Job).where(Job.document_id == d.id)).scalar_one_or_none()
    events = db.execute(select(JobEvent).where(JobEvent.document_id == d.id).order_by(JobEvent.id)).scalars().all()
    chunks = db.execute(text("SELECT count(*) FILTER (WHERE generation = :g), count(*) FROM chunks WHERE document_id = :d"),
                        {"g": d.published_generation if d.published_generation is not None else -1, "d": str(d.id)}).one()
    out = doc_out(d, job)
    out["events"] = [{"at": e.at.isoformat(), "event": e.event, "detail": e.detail} for e in events]
    out["chunks"] = {"published": chunks[0], "total_rows": chunks[1], "published_generation": d.published_generation}
    return out


@router.get("/{document_id}/extraction")
def get_extraction(document_id: uuid.UUID, download: bool = False, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    d = document_in_workspace(db, ctx, document_id)
    ex = db.get(Extraction, d.id)
    if ex is None:
        raise HTTPException(409, f"Extraction not available yet (status: {d.status})")
    headers = {"Content-Disposition": f'attachment; filename="{d.filename}.extraction.json"'} if download else {}
    return JSONResponse(ex.data, headers=headers)


@router.get("/{document_id}/file")
def get_file(document_id: uuid.UUID, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    d = document_in_workspace(db, ctx, document_id)
    f = db.get(DocumentFile, d.id)
    return Response(f.data, media_type=d.content_type, headers={
        "Content-Disposition": f'inline; filename="{d.filename}"', "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


_rendered: LRUCache = LRUCache(maxsize=64)  # (sha256, page, rotation) -> PNG bytes; authorisation happens before lookup


def _render(sha: str, page: int, rotation: int, content_type: str, data: bytes, skew: float = 0.0) -> bytes:
    key = (sha, page, rotation, skew)
    if key in _rendered:
        return _rendered[key]
    png = _render_uncached(page, rotation, content_type, data, skew)
    _rendered[key] = png
    return png


def _render_uncached(page: int, rotation: int, content_type: str, data: bytes, skew: float = 0.0) -> bytes:
    if content_type == "application/pdf":
        import pymupdf

        doc = pymupdf.open(stream=data, filetype="pdf")
        if page < 1 or page > doc.page_count:
            raise IndexError(page)
        pix = doc[page - 1].get_pixmap(dpi=110)
        from PIL import Image

        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples if pix.n == 3 else pix.samples)
    else:
        if page != 1:
            raise IndexError(page)
        from PIL import Image, ImageOps

        im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        im.thumbnail((1600, 1600))
    if rotation:
        im = im.rotate(-rotation, expand=True)  # rotation_applied is clockwise
    if skew:
        im = im.rotate(skew, fillcolor=(255, 255, 255))  # same straightening as OCR (counter-clockwise)
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


@router.get("/{document_id}/pages/{page}/image")
def page_image(document_id: uuid.UUID, page: int, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    """Page rendered in the same orientation the extraction bboxes refer to."""
    d = document_in_workspace(db, ctx, document_id)
    rotation, skew = 0, 0.0
    ex = db.get(Extraction, d.id)
    if ex is not None:
        for p in ex.data.get("pages", []):
            if p["page_number"] == page:
                rotation, skew = p.get("rotation_applied", 0), p.get("deskew_degrees", 0.0)
    f = db.get(DocumentFile, d.id)
    try:
        png = _render(d.sha256, page, rotation, d.content_type, f.data, skew)
    except IndexError:
        raise HTTPException(404, "Page not found")
    except Exception:
        raise HTTPException(422, "This file cannot be rendered (it may be damaged)")
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=300"})


@router.post("/{document_id}/retry")
def retry(document_id: uuid.UUID, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    d = document_in_workspace(db, ctx, document_id)
    try:
        jobq.manual_retry(db, d)
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    db.commit()
    return doc_out(d, db.execute(select(Job).where(Job.document_id == d.id)).scalar_one())


@router.delete("/{document_id}")
def delete_document(document_id: uuid.UUID, ctx: WorkspaceContext = Depends(workspace_context), db: Session = Depends(get_db)):
    d = document_in_workspace(db, ctx, document_id)
    if ctx.role not in MANAGER_ROLES and d.uploaded_by != ctx.user.id:
        raise HTTPException(403, "Only a firm manager or the uploader can delete this document")
    if d.status == "processing":
        raise HTTPException(409, "Document is being processed; try again when it is Ready or Failed")
    was_searchable = d.status == "ready"
    db.execute(delete(Chunk).where(Chunk.document_id == d.id))
    db.delete(d)
    if was_searchable:  # searchable set changed -> invalidate cached answers for this workspace
        db.execute(text("UPDATE workspaces SET index_version = index_version + 1 WHERE id = :id"), {"id": ctx.workspace.id})
    db.commit()
    return {"ok": True}
