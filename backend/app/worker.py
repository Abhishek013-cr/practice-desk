"""Background worker: `python -m app.worker`.

Each worker process runs WORKER_THREADS loops. A loop claims one job (fairly, see jobs.py),
runs the two stages and records the outcome:

    extraction  (skipped on retry if it already succeeded)  -> extractions row
    indexing    (chunks of a new generation, then atomic publish) -> document Ready

A heartbeat thread refreshes the job lease while a stage runs; if the process dies, another
worker re-queues the job after JOB_LEASE_SECONDS (`recover_stale`). Nothing is lost on restart:
jobs, files and extraction output all live in PostgreSQL.
"""
from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
import uuid

from sqlalchemy.orm.attributes import flag_modified

from .config import settings
from .db import SessionLocal
from .extraction.ocr import OcrUnavailable
from .extraction.pages import UnreadableDocument
from .extraction.pipeline import extract_document
from .models import Document, DocumentFile, Extraction, Job
from .services import jobs as jobq
from .services.indexing import index_document

log = logging.getLogger("worker")
STOP = threading.Event()


def _consume_fault(db, doc: Document, stage: str) -> bool:
    """Demo fault injection: fail `remaining` times at `stage`, then behave normally."""
    plan = doc.fault_plan
    if not settings.enable_fault_injection or not plan or plan.get("stage") != stage or plan.get("remaining", 0) <= 0:
        return False
    doc.fault_plan = {**plan, "remaining": plan["remaining"] - 1}
    flag_modified(doc, "fault_plan")
    db.commit()
    return True


class Heartbeat(threading.Thread):
    def __init__(self, job_id: uuid.UUID, worker_id: str):
        super().__init__(daemon=True)
        self.job_id, self.worker_id = job_id, worker_id
        self.done = threading.Event()

    def run(self):
        while not self.done.wait(settings.job_heartbeat_seconds):
            try:
                with SessionLocal() as db:
                    jobq.heartbeat(db, self.job_id, self.worker_id)
            except Exception as exc:  # pragma: no cover
                log.warning("heartbeat failed: %s", exc)


def process_job(job_id: uuid.UUID, worker_id: str) -> str:
    """Run one claimed job to completion or failure. Returns final job status."""
    hb = Heartbeat(job_id, worker_id)
    hb.start()
    stage = "extraction"
    db = SessionLocal()
    try:
        job = db.get(Job, job_id)
        doc = db.get(Document, job.document_id)
        try:
            if doc.extraction_status != "done":
                doc.extraction_status = "running"
                db.commit()
                if _consume_fault(db, doc, "extraction"):
                    raise jobq.TransientJobError("simulated transient extraction failure (e.g. OCR service timeout)")
                data = db.get(DocumentFile, doc.id).data
                started = time.time()
                result = extract_document(data, doc.content_type, str(doc.id), doc.filename)
                # idempotent: one extraction row per document, replaced on re-run
                db.merge(Extraction(document_id=doc.id, data=result))
                doc.page_count = result["page_count"]
                doc.doc_type = result["doc_type"]
                doc.extraction_status = "done"
                jobq.log_event(db, job, "extracted", f"{result['page_count']} page(s), OCR pages {result['ocr_pages'] or 'none'}, {time.time() - started:.1f}s")
                db.commit()
            else:
                jobq.log_event(db, job, "extraction_reused", "extraction already completed in an earlier attempt")
                db.commit()

            stage = "indexing"
            doc.index_status = "running"
            db.commit()
            fault = _consume_fault(db, doc, "indexing")
            count = index_document(db, doc, fault=fault)
            jobq.mark_done(db, job)
            jobq.log_event(db, job, "indexed", f"{count} chunks published")
            db.commit()
            return "done"
        except UnreadableDocument as exc:
            db.rollback()
            jobq.mark_failed_attempt(db, db.get(Job, job_id), stage, exc, permanent=True)
            db.commit()
        except (jobq.TransientJobError, OcrUnavailable) as exc:
            db.rollback()
            jobq.mark_failed_attempt(db, db.get(Job, job_id), stage, exc, permanent=False)
            db.commit()
        except Exception as exc:  # unexpected bug or DB hiccup: treat as transient, bounded by max_attempts
            log.exception("job %s failed in %s", job_id, stage)
            db.rollback()
            jobq.mark_failed_attempt(db, db.get(Job, job_id), stage, exc, permanent=False)
            db.commit()
        return db.get(Job, job_id).status
    finally:
        hb.done.set()
        db.close()


def run_once(worker_id: str) -> bool:
    """Claim and process a single job. Returns False when the queue had nothing eligible."""
    with SessionLocal() as db:
        job = jobq.claim_next(db, worker_id)
        if job is None:
            return False
        job_id = job.id
    process_job(job_id, worker_id)
    return True


def drain(worker_id: str = "test-worker", limit: int = 100) -> int:
    """Process eligible jobs until none are left (used by tests and scripts)."""
    n = 0
    while n < limit and run_once(worker_id):
        n += 1
    return n


def _loop(worker_id: str):
    while not STOP.is_set():
        try:
            if not run_once(worker_id):
                STOP.wait(settings.worker_poll_seconds)
        except Exception as exc:  # pragma: no cover - keep the loop alive (e.g. DB restart)
            log.exception("worker loop error: %s", exc)
            STOP.wait(5)


def _reaper():
    while not STOP.is_set():
        try:
            with SessionLocal() as db:
                n = jobq.recover_stale(db)
                if n:
                    log.warning("recovered %d stale job(s)", n)
        except Exception as exc:  # pragma: no cover
            log.warning("recovery check failed: %s", exc)
        STOP.wait(max(5, settings.job_lease_seconds // 3))


def main():
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    base = f"{socket.gethostname()}-{os.getpid()}"
    signal.signal(signal.SIGINT, lambda *_: STOP.set())
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    log.info("warming up models...")
    try:
        from .extraction import ocr
        from .services import embeddings

        ocr.warm_up()
        embeddings.available()
    except Exception as exc:
        log.warning("warm-up incomplete (jobs needing it will retry): %s", exc)
    with SessionLocal() as db:
        n = jobq.recover_stale(db)
        log.info("startup recovery: %d stale job(s) re-queued", n)
    threads = [threading.Thread(target=_loop, args=(f"{base}-t{i}",), daemon=True) for i in range(max(1, settings.worker_threads))]
    threads.append(threading.Thread(target=_reaper, daemon=True))
    for t in threads:
        t.start()
    log.info("worker started with %d thread(s)", settings.worker_threads)
    while not STOP.is_set():
        time.sleep(0.5)
    log.info("worker stopping")


if __name__ == "__main__":
    main()
