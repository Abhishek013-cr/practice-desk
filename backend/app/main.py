"""FastAPI application entry point: `uvicorn app.main:app`."""
from __future__ import annotations

import logging
import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from .config import settings
from .db import SessionLocal
from .routers import auth, chat, documents, firms

logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = FastAPI(title="Practice Desk API", version="1.0.0",
              description="Document intelligence for accounting practices. See LLD/02_api_contracts.md.")
app.add_middleware(
    CORSMiddleware, allow_origins=settings.cors_origin_list, allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return response


@app.exception_handler(Exception)
async def unhandled(request: Request, exc: Exception):  # never leak stack traces / internals to clients
    logging.getLogger("api").exception("unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse({"detail": "Internal server error"}, status_code=500)


for r in (auth.router, firms.router, documents.router, chat.router):
    app.include_router(r)


@app.get("/api/health")
def health():
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "ok"}
    except Exception:
        return JSONResponse({"status": "degraded", "database": "unavailable"}, status_code=503)


@app.get("/api/config")
def public_config():
    """Non-secret limits shown in the UI."""
    return {
        "max_upload_mb": settings.max_upload_mb, "max_files_per_batch": settings.max_files_per_batch,
        "max_pdfs_per_workspace": settings.max_pdfs_per_workspace, "max_images_per_workspace": settings.max_images_per_workspace,
        "max_pdf_pages": settings.max_pdf_pages, "accepted_types": ["application/pdf", "image/png", "image/jpeg"],
        "fault_injection": settings.enable_fault_injection, "llm_enabled": bool(settings.llm_base_url and settings.llm_model),
    }


# Serve the built React app (single origin in production). API routes are registered first.
if settings.frontend_dist and os.path.isdir(settings.frontend_dist):
    assets = os.path.join(settings.frontend_dist, "assets")
    if os.path.isdir(assets):
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            return JSONResponse({"detail": "Not found"}, status_code=404)
        candidate = os.path.realpath(os.path.join(settings.frontend_dist, path))
        root = os.path.realpath(settings.frontend_dist)
        if path and candidate.startswith(root) and os.path.isfile(candidate):
            return FileResponse(candidate)
        return FileResponse(os.path.join(root, "index.html"))
