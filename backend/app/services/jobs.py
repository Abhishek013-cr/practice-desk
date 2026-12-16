"""Persistent job queue on PostgreSQL (no Redis/Celery). LLD/05_jobs_and_retries.md.

State machine (jobs.status / documents.status):

    queued --claim--> processing --success--> done / ready
                          |--transient error, attempts < max--> queued (next_run_at = now + backoff)
                          |--transient error, attempts = max---> failed
                          |--permanent error (corrupt file)----> failed (no retry)
    failed --manual retry (POST /retry)--> queued (attempts reset)
    processing with stale heartbeat (worker died) --recover_stale--> queued

Fairness: a job is claimable only if its firm has fewer than MAX_RUNNING_JOBS_PER_FIRM jobs in
`processing`, and firms with fewer running jobs are served first (then oldest job first).
`FOR UPDATE SKIP LOCKED` lets several worker processes claim concurrently without blocking.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from ..config import settings
from ..models import Document, Job, JobEvent


class PermanentJobError(Exception):
    """Retrying cannot help (unreadable/corrupt file, unsupported content)."""


class TransientJobError(Exception):
    """Retry may help (dependency unavailable, timeout, simulated fault)."""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def log_event(db: Session, job: Job, event: str, detail: str = "") -> None:
    db.add(JobEvent(job_id=job.id, document_id=job.document_id, event=event, detail=detail[:2000]))


def enqueue(db: Session, doc: Document) -> Job:
    job = Job(document_id=doc.id, firm_id=doc.firm_id, workspace_id=doc.workspace_id,
              max_attempts=settings.job_max_attempts, next_run_at=utcnow())
    db.add(job)
    db.flush()
    log_event(db, job, "queued", "upload accepted")
    return job


CLAIM_SQL = text(
    """
    WITH running AS (
        SELECT firm_id, count(*) AS n FROM jobs WHERE status = 'processing' GROUP BY firm_id
    )
    SELECT j.id FROM jobs j
    LEFT JOIN running r ON r.firm_id = j.firm_id
    WHERE j.status = 'queued' AND j.next_run_at <= now()
      AND COALESCE(r.n, 0) < :per_firm_cap
    ORDER BY COALESCE(r.n, 0) ASC, j.next_run_at ASC, j.created_at ASC
    LIMIT 1
    FOR UPDATE OF j SKIP LOCKED
    """
)


def claim_next(db: Session, worker_id: str) -> Job | None:
    """Atomically move one eligible job to `processing`. Commits."""
    row = db.execute(CLAIM_SQL, {"per_firm_cap": settings.max_running_jobs_per_firm}).first()
    if row is None:
        db.rollback()
        return None
    job = db.get(Job, row[0])
    job.status = "processing"
    job.attempts += 1
    job.locked_by = worker_id
    job.heartbeat_at = utcnow()
    job.started_at = job.started_at or utcnow()
    doc = db.get(Document, job.document_id)
    doc.status = "processing"
    log_event(db, job, "processing", f"attempt {job.attempts}/{job.max_attempts} by {worker_id}")
    db.commit()
    return job


def heartbeat(db: Session, job_id: uuid.UUID, worker_id: str) -> None:
    db.execute(update(Job).where(Job.id == job_id, Job.locked_by == worker_id, Job.status == "processing").values(heartbeat_at=utcnow()))
    db.commit()


def mark_done(db: Session, job: Job) -> None:
    job.status = "done"
    job.locked_by = None
    job.finished_at = utcnow()
    job.last_error = None
    job.error_stage = None
    log_event(db, job, "ready", "extraction and indexing complete; document is searchable")


def mark_failed_attempt(db: Session, job: Job, stage: str, error: Exception, permanent: bool) -> None:
    """Record a failed attempt; schedule a retry with exponential backoff or fail for good."""
    doc = db.get(Document, job.document_id)
    message = f"{error.__class__.__name__}: {error}"[:1000]
    job.last_error = message
    job.error_stage = stage
    job.locked_by = None
    doc.error_stage = stage
    doc.error_message = message
    if stage == "extraction":
        doc.extraction_status = "failed"
    else:
        doc.index_status = "failed"
    if not permanent and job.attempts < job.max_attempts:
        delay = settings.job_backoff_seconds * (2 ** (job.attempts - 1))
        job.status = "queued"
        job.next_run_at = utcnow() + timedelta(seconds=delay)
        doc.status = "queued"
        log_event(db, job, "retry_scheduled", f"{stage} failed (attempt {job.attempts}/{job.max_attempts}): {message}; retry in {delay}s")
    else:
        job.status = "failed"
        job.finished_at = utcnow()
        doc.status = "failed"
        reason = "permanent error, not retried" if permanent else f"gave up after {job.attempts} attempts"
        log_event(db, job, "failed", f"{stage} failed ({reason}): {message}")


def manual_retry(db: Session, doc: Document) -> Job:
    """User-initiated retry of a Failed document. Resumes from the failed stage."""
    job = db.execute(select(Job).where(Job.document_id == doc.id)).scalar_one()
    if job.status != "failed":
        raise ValueError("Only failed documents can be retried")
    job.status = "queued"
    job.attempts = 0
    job.next_run_at = utcnow()
    job.finished_at = None
    doc.status = "queued"
    log_event(db, job, "manual_retry", f"retry requested; resumes at {'indexing' if doc.extraction_status == 'done' else 'extraction'}")
    return job


def recover_stale(db: Session) -> int:
    """Re-queue jobs whose worker stopped heart-beating (crash / restart). Returns count."""
    cutoff = utcnow() - timedelta(seconds=settings.job_lease_seconds)
    stale = list(db.execute(
        select(Job).where(Job.status == "processing", Job.heartbeat_at < cutoff).with_for_update(skip_locked=True)
    ).scalars())
    for job in stale:
        doc = db.get(Document, job.document_id)
        if job.attempts >= job.max_attempts:
            job.status = "failed"
            doc.status = "failed"
            doc.error_message = doc.error_message or "worker stopped repeatedly while processing"
            log_event(db, job, "failed", f"lease expired (worker {job.locked_by} gone) and no attempts left")
        else:
            job.status = "queued"
            job.next_run_at = utcnow()
            doc.status = "queued"
            log_event(db, job, "recovered", f"lease expired (worker {job.locked_by} stopped); re-queued")
        job.locked_by = None
    db.commit()
    return len(stale)


def queue_stats(db: Session, firm_id=None) -> dict:
    """Backlog signals: job counts by status and age of the oldest eligible queued job.
    Scoped to one firm for the in-app ops panel (other tenants' activity is not exposed)."""
    rows = db.execute(text(
        """SELECT status, count(*), EXTRACT(EPOCH FROM (now() - min(created_at))) FROM jobs
           WHERE (CAST(:f AS uuid) IS NULL OR firm_id = CAST(:f AS uuid)) GROUP BY status"""
    ), {"f": str(firm_id) if firm_id else None}).all()
    stats = {r[0]: {"count": r[1], "oldest_age_seconds": round(float(r[2] or 0), 1)} for r in rows}
    oldest_queued = db.execute(text(
        """SELECT EXTRACT(EPOCH FROM (now() - min(next_run_at))) FROM jobs WHERE status='queued' AND next_run_at <= now()
           AND (CAST(:f AS uuid) IS NULL OR firm_id = CAST(:f AS uuid))"""), {"f": str(firm_id) if firm_id else None}).scalar()
    stats["queue_age_seconds"] = round(float(oldest_queued or 0), 1)
    return stats
