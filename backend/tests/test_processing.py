"""Background processing, deduplication, retries and recovery. Evaluation checks E9-E15."""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select, text

from app.db import SessionLocal
from app.models import Chunk, Document, Job, JobEvent
from app.services import jobs as jobq

from .conftest import drain, fixture_path, make_firm, make_workspace, register, upload


@pytest.fixture(scope="module")
def ctx(client):
    owner = register(client)
    firm = make_firm(client, owner, "Processing Firm")
    ws = make_workspace(client, owner, firm, "Processing Client")
    return {"owner": owner, "firm": firm, "ws": ws}


def doc_status(doc_id):
    with SessionLocal() as db:
        d = db.get(Document, doc_id)
        return d.status, d.extraction_status, d.index_status


def events(doc_id):
    with SessionLocal() as db:
        return [e.event for e in db.execute(select(JobEvent).where(JobEvent.document_id == doc_id).order_by(JobEvent.id)).scalars()]


def published_chunks(doc_id):
    with SessionLocal() as db:
        d = db.get(Document, doc_id)
        total = db.execute(select(func.count()).select_from(Chunk).where(Chunk.document_id == doc_id)).scalar()
        pub = db.execute(select(func.count()).select_from(Chunk).where(Chunk.document_id == doc_id, Chunk.generation == d.published_generation)).scalar()
        return pub, total


def test_e15_upload_is_acknowledged_immediately_then_transitions(client, ctx):
    r = upload(client, ctx["owner"], ctx["ws"], fixture_path("04_OCR_And_Recovery", "01_text_invoice.pdf"))
    assert r["status"] == "accepted" and r["document_id"] and r["job_id"]
    assert doc_status(r["document_id"]) == ("queued", "pending", "pending")     # nothing processed synchronously
    drain()
    assert doc_status(r["document_id"]) == ("ready", "done", "done")
    assert events(r["document_id"]) == ["queued", "processing", "extracted", "ready", "indexed"]


def test_e11_exact_duplicate_creates_no_new_record(client, ctx):
    path = fixture_path("04_OCR_And_Recovery", "01_text_invoice.pdf")
    first = upload(client, ctx["owner"], ctx["ws"], path)                 # same bytes as previous test
    again = upload(client, ctx["owner"], ctx["ws"], path, name="renamed_copy.pdf")
    assert first["status"] == again["status"] == "duplicate"
    with SessionLocal() as db:
        n = db.execute(select(func.count()).select_from(Document).where(Document.workspace_id == ctx["ws"])).scalar()
    assert n == 1
    res = client.post(f"/api/workspaces/{ctx['ws']}/search", json={"question": "Dock labels cable trays"}, headers=ctx["owner"]["h"]).json()["results"]
    assert len({r["document_id"] for r in res}) == 1                     # no duplicate search hits


def test_e12_same_filename_different_bytes_is_a_new_document(client, ctx, tmp_path):
    a = fixture_path("04_OCR_And_Recovery", "01_text_invoice.pdf")
    b = fixture_path("01_Juniper_Transit", "03_safety_footwear_invoice.pdf")
    r = upload(client, ctx["owner"], ctx["ws"], b, name=a.name)
    assert r["status"] == "accepted"
    with SessionLocal() as db:
        names = db.execute(select(Document.filename, Document.sha256).where(Document.workspace_id == ctx["ws"])).all()
    assert len(names) == 2 and names[0][0] == names[1][0] and names[0][1] != names[1][1]
    drain()


def test_rejects_unsupported_and_mismatched_files(client, ctx):
    h = ctx["owner"]["h"]
    r = client.post(f"/api/workspaces/{ctx['ws']}/documents", files=[("files", ("notes.txt", b"hello"))], headers=h).json()["results"][0]
    assert r["status"] == "rejected" and "Unsupported" in r["error"]
    r = client.post(f"/api/workspaces/{ctx['ws']}/documents", files=[("files", ("fake.png", b"%PDF-1.4 tiny"))], headers=h).json()["results"][0]
    assert r["status"] == "rejected" and "extension" in r["error"]
    r = client.post(f"/api/workspaces/{ctx['ws']}/documents", files=[("files", ("empty.pdf", b""))], headers=h).json()["results"][0]
    assert r["status"] == "rejected" and "empty" in r["error"]


def test_e13_corrupted_pdf_fails_without_blocking_other_jobs(client, ctx):
    bad = upload(client, ctx["owner"], ctx["ws"], fixture_path("04_OCR_And_Recovery", "corrupted_invoice_expected_failure.pdf"))
    good = upload(client, ctx["owner"], ctx["ws"], fixture_path("01_Juniper_Transit", "01_steel_tax_invoice.pdf"))
    drain()
    with SessionLocal() as db:
        d = db.get(Document, bad["document_id"])
        job = db.execute(select(Job).where(Job.document_id == d.id)).scalar_one()
        assert d.status == "failed" and d.error_stage == "extraction" and "damaged" in d.error_message
        assert job.attempts == 1                                              # permanent error: not retried
    assert doc_status(good["document_id"])[0] == "ready"


def test_e14_transient_indexing_failure_after_partial_write_retries_idempotently(client, ctx):
    path = fixture_path("03_Cedar_Fulfilment", "02_vendor_agreement_24_pages.pdf")   # >100 chunks -> several batches
    r = upload(client, ctx["owner"], ctx["ws"], path, simulate="indexing_transient")
    from app.worker import run_once

    assert run_once("pytest-worker")                                          # attempt 1: fails after 1st batch
    with SessionLocal() as db:
        d = db.get(Document, r["document_id"])
        assert d.status == "queued" and d.index_status == "failed" and d.extraction_status == "done"
        partial = db.execute(select(func.count()).select_from(Chunk).where(Chunk.document_id == d.id)).scalar()
        assert partial > 0 and d.published_generation is None                # partial rows exist but are unpublished
    res = client.post(f"/api/workspaces/{ctx['ws']}/search", json={"question": "temperature-controlled shipment remedy request"}, headers=ctx["owner"]["h"]).json()["results"]
    assert all(x["document_id"] != r["document_id"] for x in res)             # partial index never served
    drain()                                                                   # attempt 2 succeeds
    pub, total = published_chunks(r["document_id"])
    assert doc_status(r["document_id"]) == ("ready", "done", "done")
    assert pub == total and pub > 100                                         # no duplicate/leftover chunks
    ev = events(r["document_id"])
    assert "retry_scheduled" in ev and "extraction_reused" in ev              # extraction not repeated


def test_bounded_retries_then_manual_retry(client, ctx):
    r = upload(client, ctx["owner"], ctx["ws"], fixture_path("02_Meridian_Venue_Works", "02_credit_note_with_original_reference.pdf"), simulate="indexing_persistent")
    drain()
    with SessionLocal() as db:
        d = db.get(Document, r["document_id"])
        job = db.execute(select(Job).where(Job.document_id == d.id)).scalar_one()
        assert d.status == "failed" and d.error_stage == "indexing" and job.attempts == job.max_attempts == 3
    resp = client.post(f"/api/workspaces/{ctx['ws']}/documents/{r['document_id']}/retry", headers=ctx["owner"]["h"])
    assert resp.status_code == 200 and resp.json()["status"] == "queued"
    drain()
    assert doc_status(r["document_id"])[0] == "ready"
    assert client.post(f"/api/workspaces/{ctx['ws']}/documents/{r['document_id']}/retry", headers=ctx["owner"]["h"]).status_code == 409


def test_e15_restart_recovery_requeues_stale_processing_job(client, ctx):
    r = upload(client, ctx["owner"], ctx["ws"], fixture_path("03_Cedar_Fulfilment", "01_cold_chain_service_notice.pdf"))
    with SessionLocal() as db:
        job = jobq.claim_next(db, "worker-that-crashes")                     # claimed, then the worker "dies"
        assert job.document_id.hex == r["document_id"].replace("-", "")
        db.execute(text("UPDATE jobs SET heartbeat_at = now() - interval '10 minutes' WHERE id = :id"), {"id": job.id})
        db.commit()
        assert jobq.recover_stale(db) == 1
        assert db.get(Job, job.id).status == "queued"
    drain()
    assert doc_status(r["document_id"])[0] == "ready"
    assert "recovered" in events(r["document_id"])


def test_fair_scheduling_caps_running_jobs_per_firm(client):
    o1, o2 = register(client), register(client)
    f1, f2 = make_firm(client, o1, "Busy firm"), make_firm(client, o2, "Quiet firm")
    w1, w2 = make_workspace(client, o1, f1), make_workspace(client, o2, f2)
    for name in ("01_steel_tax_invoice.pdf", "03_safety_footwear_invoice.pdf"):
        upload(client, o1, w1, fixture_path("01_Juniper_Transit", name))
    upload(client, o2, w2, fixture_path("02_Meridian_Venue_Works", "01_steel_distributor_invoice.pdf"))
    with SessionLocal() as db:
        first = jobq.claim_next(db, "w1")
        second = jobq.claim_next(db, "w2")
        third = jobq.claim_next(db, "w3")
        assert str(first.firm_id) == f1                                       # oldest job first
        assert str(second.firm_id) == f2                                      # busy firm at its cap -> other firm served
        assert third is None                                                  # both firms at cap (1 running each)
        db.execute(text("UPDATE jobs SET status='queued', attempts=0, locked_by=NULL WHERE status='processing'"))
        db.execute(text("UPDATE documents SET status='queued' WHERE status='processing'"))
        db.commit()
    drain()


def test_e9_e10_search_during_processing_and_new_doc_becomes_searchable(client, ctx):
    h = ctx["owner"]["h"]
    q = {"question": "Who supplied the timber?"}
    r = upload(client, ctx["owner"], ctx["ws"], fixture_path("01_Juniper_Transit", "02_timber_handwritten_scan.pdf"))
    # while queued: existing Ready documents remain searchable, the new one is invisible
    res = client.post(f"/api/workspaces/{ctx['ws']}/search", json={"question": "steel tax invoice Northforge"}, headers=h).json()["results"]
    assert res and all(x["document_id"] != r["document_id"] for x in res)
    sid = client.post(f"/api/workspaces/{ctx['ws']}/chats", json={}, headers=h).json()["id"]
    before = client.post(f"/api/workspaces/{ctx['ws']}/chats/{sid}/messages", json=q, headers=h).json()
    assert "Cedarline" not in before["content"]
    drain()
    after = client.post(f"/api/workspaces/{ctx['ws']}/chats/{sid}/messages", json=q, headers=h).json()
    assert "Cedarline Timber Company" in after["content"]
    assert after["payload"]["meta"]["cache"] == "MISS"                         # index_version changed -> not stale
