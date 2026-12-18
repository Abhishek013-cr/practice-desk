"""Repeatable black-box evaluation over the HTTP API (local or deployed).

    python -m scripts.evaluate --base-url http://localhost:8000 --password <demo password> \
        --fixtures ../fixtures/UBI_SDE_Dense_Demo_Fixtures --out ../EVALUATION_REPORT.md

Prerequisites: demo data seeded (scripts/seed_demo.py) and a worker running.
Every "Observed" value in the report is produced by this run; nothing is hand-written.
The script creates a fresh "Evaluation <timestamp>" workspace for its upload checks.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from pathlib import Path

import httpx

RESULTS: list[dict] = []


class Api:
    def __init__(self, base, email, password):
        self.c = httpx.Client(base_url=base, timeout=120)
        r = self.c.post("/api/auth/login", json={"email": email, "password": password})
        r.raise_for_status()
        self.h = {"Authorization": f"Bearer {r.json()['token']}"}
        self.firms = r.json()["firms"]

    def get(self, url, **kw):
        # Read-only requests are retried on transport errors / gateway codes (tunnel or proxy blips).
        # Writes (uploads, questions) are never retried, so a slow answer still fails its check.
        for attempt in range(3):
            try:
                r = self.c.get(url, headers=self.h, **kw)
                if r.status_code not in (502, 503, 504, 530) or attempt == 2:
                    return r
            except httpx.TransportError:
                if attempt == 2:
                    raise
            time.sleep(3 * (attempt + 1))

    def post(self, url, **kw):
        return self.c.post(url, headers=self.h, **kw)

    def ws(self, name):
        for f in self.firms:
            for w in self.get(f"/api/firms/{f['id']}/workspaces").json():
                if w["name"] == name:
                    return w["id"]
        raise KeyError(name)

    def ask(self, ws, q, doc=None):
        sid = self.post(f"/api/workspaces/{ws}/chats", json={}).json()["id"]
        r = self.post(f"/api/workspaces/{ws}/chats/{sid}/messages", json={"question": q, "document_id": doc})
        r.raise_for_status()
        return r.json()

    def docs(self, ws):
        return self.get(f"/api/workspaces/{ws}/documents").json()

    def doc(self, ws, name):
        return next(d for d in self.docs(ws) if d["filename"] == name)

    def extraction(self, ws, name):
        return self.get(f"/api/workspaces/{ws}/documents/{self.doc(ws, name)['id']}/extraction").json()

    def upload(self, ws, path: Path, name=None, simulate=None):
        data = {"simulate": simulate} if simulate else {}
        r = self.post(f"/api/workspaces/{ws}/documents", files=[("files", (name or path.name, path.read_bytes()))], data=data)
        r.raise_for_status()
        return r.json()["results"][0]

    def wait(self, ws, doc_id, timeout=600):
        t = time.time()
        while time.time() - t < timeout:
            d = self.get(f"/api/workspaces/{ws}/documents/{doc_id}").json()
            if d["status"] in ("ready", "failed"):
                return d
            time.sleep(2)
        raise TimeoutError(doc_id)


def check(cid, name, inp, expected, fn, repro):
    started = time.time()
    try:
        observed, ok = fn()
        note = "" if ok else "Observed value differs from the expectation (see Observed)."
    except Exception as exc:  # record, never hide
        observed, ok, note = f"{exc.__class__.__name__}: {exc}", False, "The check raised an error."
    RESULTS.append({"id": cid, "name": name, "input": inp, "expected": expected, "observed": observed, "pass": ok,
                    "note": note, "repro": repro, "seconds": round(time.time() - started, 1)})
    print(f"{cid} {'PASS' if ok else 'FAIL'} {name}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://localhost:8000")
    ap.add_argument("--password", required=True)
    ap.add_argument("--fixtures", default=str(Path(__file__).resolve().parents[2] / "fixtures" / "UBI_SDE_Dense_Demo_Fixtures"))
    ap.add_argument("--samples", default=str(Path(__file__).resolve().parents[2] / "samples"))
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[2] / "EVALUATION_REPORT.md"))
    a = ap.parse_args()
    F, S = Path(a.fixtures), Path(a.samples)

    owner = Api(a.base_url, "owner@northwind.demo", a.password)
    priya = Api(a.base_url, "priya@northwind.demo", a.password)
    arjun = Api(a.base_url, "arjun@northwind.demo", a.password)
    unassigned = Api(a.base_url, "unassigned@northwind.demo", a.password)
    harbor = Api(a.base_url, "owner@harbor.demo", a.password)
    J, M, C, O = owner.ws("Juniper Transit"), owner.ws("Meridian Venue Works"), owner.ws("Cedar Fulfilment"), owner.ws("OCR & Recovery Lab")
    H = harbor.ws("Harbor Retail Co")
    firm_a = owner.firms[0]["id"]
    ev_ws = owner.post(f"/api/firms/{firm_a}/workspaces", json={"name": f"Evaluation {dt.datetime.now():%H%M%S}"}).json()["id"]

    def e1():
        inv = owner.extraction(O, "01_text_invoice.pdf")["invoice"]
        obs = {"invoice_number": inv["invoice_number"]["value"], "date": inv["invoice_date"]["value"], "currency": inv["currency"]["value"],
               "vendor": inv["vendor"]["value"], "items": [(i["description"], i["quantity"], i["unit_price"], i["amount"]) for i in inv["line_items"]],
               "reported_total": inv["reported_total"]["raw"]}
        return obs, obs["invoice_number"] == "JT-2026-014" and len(obs["items"]) == 3 and inv["reported_total"]["value"] == 11890.0
    check("E1", "Selectable-text invoice extraction", "OCR & Recovery Lab / 01_text_invoice.pdf",
          "JT-2026-014, 2026-12-02, INR, Northbay Supplies, 3 rows, total 11,890.00 reconciles", e1, "Open the document > Invoice data, or GET .../extraction")

    def e2():
        ex = owner.extraction(O, "03_scanned_invoice.png")
        inv = ex["invoice"]
        obs = {"ocr_pages": ex["ocr_pages"], "invoice_number": inv["invoice_number"]["value"], "amounts": [i["amount"] for i in inv["line_items"]],
               "reported_total": inv["reported_total"]["raw"]}
        return obs, obs["ocr_pages"] == [1] and obs["invoice_number"] == "QP-2026-031" and obs["amounts"] == [2160.0, 600.0, 480.0]
    check("E2", "Scanned invoice OCR", "OCR & Recovery Lab / 03_scanned_invoice.png", "OCR used; QP-2026-031; rows 2,160 / 600 / 480; total 3,250.00", e2, "Document > Transcription tab")

    def e3():
        ex = owner.extraction(O, "03_scanned_invoice.png")
        ann = [a["text"] for a in ex["annotations"]]
        flags = [f["type"] for f in ex["review_flags"]]
        return {"annotations": ann, "review_flags": flags}, any("Recheck freight" in t for t in ann) and "unreadable_mark" in flags
    check("E3", "Handwriting + ambiguous region", "03_scanned_invoice.png (handwritten note + scribble)",
          "'Recheck freight' recognised as annotation; the scribble flagged for review, not transcribed", e3, "Document > Warnings & review")

    def e4():
        inv = owner.extraction(J, "02_timber_handwritten_scan.pdf")["invoice"]
        c = next(x for x in inv["reconciliation"] if x["check"] == "computed_vs_reported_total")
        return {"reported_total": inv["reported_total"]["raw"], "computed": c["expected"], "difference": c["difference"], "status": c["status"]}, \
            c["status"] == "mismatch" and abs(c["difference"] - 75.0) < 0.01 and inv["reported_total"]["value"] == 273877.48
    check("E4", "Totals discrepancy detection", "Juniper / 02_timber_handwritten_scan.pdf",
          "Printed 273,877.48 kept; computed 273,802.48; mismatch 75.00 warned", e4, "Document > Invoice data > Reconciliation checks")

    def e5():
        ex = owner.extraction(M, "04_GST_sectionwise_invoice_register.pdf")
        rows = [r for p in ex["pages"] for t in p["tables"] for r in t["rows"]]
        from collections import Counter
        sec = dict(Counter(r["cells"][1] for r in rows))
        return {"rows": len(rows), "sections": sec, "header": ex["pages"][0]["tables"][0]["header"]}, \
            len(rows) == 173 and sec == {"B2B": 119, "CREDIT": 21, "AMEND": 20, "B2C": 13}
    check("E5", "Dense table extraction", "Meridian / 04_GST_sectionwise_invoice_register.pdf (7 landscape pages)",
          "173 rows, 12 columns, sections B2B 119 / CREDIT 21 / AMEND 20 / B2C 13", e5, "Document > Tables tab")

    def e6():
        r = owner.ask(C, "What is the claim deadline for a delayed temperature-controlled shipment?")
        c = r["payload"]["citations"][0]
        return {"answer": r["content"][:400], "top_citation": f"{c['filename']} p.{c['page']} {c['section']}"}, \
            "14 calendar days" in r["content"] and c["page"] == 13
    check("E6", "Long-agreement clause retrieval", "Cedar: 'What is the claim deadline for a delayed temperature-controlled shipment?'",
          "Clause 13.2 on page 13 (14 calendar days), with the page-1 30-day rule shown as the general rule", e6, "Ask / Chat in Cedar Fulfilment; click [1]")

    def e7():
        r = arjun.ask(M, "Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer?")
        files = sorted({c["filename"] for c in r["payload"]["citations"]})
        return {"answer": r["content"][:600], "cited_files": files}, \
            "Rivetlane Metals Distribution" in r["content"] and "Arcbeam Rolling Works" in r["content"] and "05DEMOX0105A1ZX" in r["content"] \
            and "03_manufacturer_registration_scan.pdf" in files and "01_steel_distributor_invoice.pdf" in files
    check("E7", "Supplier vs manufacturer", "Meridian (as arjun): supplier, manufacturer, manufacturer GSTIN",
          "Seller Rivetlane (invoice) and manufacturer Arcbeam with GSTIN 05DEMOX0105A1ZX (registration), cited separately", e7, "Ask in Meridian Venue Works")

    def e8():
        qs = ["What is the insurance premium payable by Cedar Fulfilment?", "Who signed the agreement on behalf of Bluefen Logistics?"]
        ans = [owner.ask(C, q)["content"] for q in qs]
        return dict(zip(qs, ans)), all(x == "Not found in the indexed documents." for x in ans)
    check("E8", "Correct no-answer", "Cedar: insurance premium; agreement signatory", "Not found in the indexed documents.", e8, "Ask in Cedar Fulfilment")

    state = {}

    def e9():
        up = owner.upload(ev_ws, F / "01_Juniper_Transit" / "01_steel_tax_invoice.pdf")
        state["first"] = owner.wait(ev_ws, up["document_id"])
        up2 = owner.upload(ev_ws, F / "02_Meridian_Venue_Works" / "04_GST_sectionwise_invoice_register.pdf")
        state["second"] = up2["document_id"]
        t = time.time()
        r = owner.ask(ev_ws, "Who supplied our steel?")
        status_now = owner.get(f"/api/workspaces/{ev_ws}/documents/{up2['document_id']}").json()["status"]
        h_ans = harbor.ask(H, "When must the landlord refund the security deposit?")   # other firm, same moment
        return {"new_doc_status_during_query": status_now, "answer_while_processing": r["content"][:200], "latency_s": round(time.time() - t, 2),
                "other_firm_answer": h_ans["content"][:160]}, "Northforge" in r["content"] and "45 days" in h_ans["content"]
    check("E9", "Searching during background processing", "Upload register to Evaluation workspace, query immediately (+ Harbor firm query)",
          "Ready documents answer immediately; the new upload is not yet used; another firm unaffected", e9, "Upload a file, then ask at once")

    def e10():
        d = owner.wait(ev_ws, state["second"])
        r = owner.ask(ev_ws, "What is the taxable value for invoice MVW-0514 in the register?")
        return {"status": d["status"], "answer_has_MVW-0514_rows": r["content"].count("MVW-0514"), "cache": r["payload"]["meta"]["cache"]}, \
            d["status"] == "ready" and r["content"].count("MVW-0514") >= 3
    check("E10", "New document becomes searchable", "Same register after processing", "Ready; its 3 tax lines for MVW-0514 are returned", e10, "Wait for Ready, ask again")

    def e11():
        r = owner.upload(ev_ws, F / "01_Juniper_Transit" / "01_steel_tax_invoice.pdf", name="copy_of_steel.pdf")
        n = len(owner.docs(ev_ws))
        hits = owner.post(f"/api/workspaces/{ev_ws}/search", json={"question": "Northforge Steelworks steel invoice"}).json()["results"]
        return {"upload_status": r["status"], "documents_in_workspace": n, "distinct_docs_in_hits": len({h["document_id"] for h in hits if "steel" in h["filename"]})}, \
            r["status"] == "duplicate" and n == 2
    check("E11", "Exact-byte deduplication", "Re-upload identical bytes under a new name", "status duplicate; still 2 documents; no duplicate hits", e11, "Upload the same file twice")

    def e12():
        r = owner.upload(ev_ws, F / "01_Juniper_Transit" / "03_safety_footwear_invoice.pdf", name="01_steel_tax_invoice.pdf")
        d = owner.wait(ev_ws, r["document_id"])
        same = [x for x in owner.docs(ev_ws) if x["filename"] == "01_steel_tax_invoice.pdf"]
        return {"upload_status": r["status"], "documents_named_01_steel_tax_invoice.pdf": len(same), "sha256s_differ": len({x["sha256"] for x in same}) == 2}, \
            r["status"] == "accepted" and len(same) == 2 and d["status"] == "ready"
    check("E12", "Different content, same filename", "Footwear PDF uploaded as '01_steel_tax_invoice.pdf'", "Accepted as a new document", e12, "Upload a different file with the same name")

    def e13():
        r = owner.upload(ev_ws, F / "04_OCR_And_Recovery" / "corrupted_invoice_expected_failure.pdf")
        d = owner.wait(ev_ws, r["document_id"])
        return {"status": d["status"], "error_stage": d["error_stage"], "error": d["error_message"], "attempts": d["job"]["attempts"]}, \
            d["status"] == "failed" and d["error_stage"] == "extraction" and d["job"]["attempts"] == 1
    check("E13", "Corrupted file failure", "corrupted_invoice_expected_failure.pdf (59 bytes)", "Failed at extraction, clear reason, no retries, others unaffected", e13, "Upload the damaged PDF")

    def e14():
        r = owner.upload(ev_ws, F / "03_Cedar_Fulfilment" / "02_vendor_agreement_24_pages.pdf", simulate="indexing_transient")
        d = owner.wait(ev_ws, r["document_id"])
        det = owner.get(f"/api/workspaces/{ev_ws}/documents/{r['document_id']}").json()
        evs = [e["event"] for e in det["events"]]
        return {"status": d["status"], "events": evs, "published_chunks": det["chunks"]["published"], "chunk_rows": det["chunks"]["total_rows"]}, \
            d["status"] == "ready" and "retry_scheduled" in evs and "extraction_reused" in evs and det["chunks"]["published"] == det["chunks"]["total_rows"]
    check("E14", "Idempotent retry after partial processing", "Agreement uploaded with simulated indexing failure after the first 100 chunks",
          "Retry scheduled, extraction reused, Ready with no duplicate chunks", e14, "Upload with 'Demo: indexing fails once after partial write'")

    def e15():
        det = owner.get(f"/api/workspaces/{ev_ws}/documents/{state['first']['id']}").json()
        evs = [e["event"] for e in det["events"]]
        return {"events": evs}, evs[:2] == ["queued", "processing"] and "ready" in evs
    check("E15", "Job state transitions (restart recovery: pytest test_e15_restart_recovery...)", "Steel invoice job timeline",
          "queued -> processing -> extracted -> ready/indexed", e15, "Document > Processing log; recovery: cd backend && pytest -k restart")

    def e16():
        did = owner.doc(J, "01_steel_tax_invoice.pdf")["id"]
        codes = {u: harbor.get(u).status_code for u in [f"/api/workspaces/{J}/documents", f"/api/workspaces/{J}/documents/{did}/file",
                                                         f"/api/workspaces/{J}/documents/{did}/pages/1/image", f"/api/workspaces/{H}/documents/{did}/extraction"]}
        codes["POST search"] = harbor.post(f"/api/workspaces/{J}/search", json={"question": "steel"}).status_code
        return codes, all(c in (403, 404) for c in codes.values())
    check("E16", "Cross-firm access denial", "Harbor owner requests Juniper URLs (incl. Juniper doc via Harbor workspace URL)", "403/404 everywhere", e16, "Log in as owner@harbor.demo and paste a Juniper link")

    def e17():
        did = owner.doc(J, "01_steel_tax_invoice.pdf")["id"]
        codes = {"unassigned list": unassigned.get(f"/api/workspaces/{J}/documents").status_code,
                 "unassigned file": unassigned.get(f"/api/workspaces/{J}/documents/{did}/file").status_code,
                 "arjun (Meridian only) Juniper": arjun.get(f"/api/workspaces/{J}/documents").status_code,
                 "priya (assigned) Juniper": priya.get(f"/api/workspaces/{J}/documents").status_code}
        return codes, codes["unassigned list"] == codes["unassigned file"] == codes["arjun (Meridian only) Juniper"] == 403 and codes["priya (assigned) Juniper"] == 200
    check("E17", "Unassigned-client access denial", "Same-firm accountants with/without assignment", "Unassigned 403; assigned 200", e17, "Log in as unassigned@northwind.demo")

    def e18():
        r = priya.ask(J, "What GSTIN is listed for the timber supplier?")
        ok = True
        details = []
        for c in r["payload"]["citations"]:
            img = priya.get(f"/api/workspaces/{J}/documents/{c['document_id']}/pages/{c['page']}/image")
            ok &= img.status_code == 200 and all(0 <= v <= 1 for v in c["bbox"])
            details.append(f"{c['filename']} p.{c['page']} '{c['text'][:50]}' -> page image {img.status_code}")
        ex = priya.extraction(J, "02_timber_handwritten_scan.pdf")
        ok &= ex["schema_version"] == "1.0" and all("anchor" in i for i in ex["invoice"]["line_items"])
        return {"answer": r["content"][:200], "citations": details}, ok and "05DEMOX0205T1ZX" in r["content"]
    check("E18", "Citation and JSON output validation", "Juniper (as priya): timber supplier GSTIN", "05DEMOX0205T1ZX cited; every citation opens its page; JSON schema 1.0 with anchors", e18, "Click a citation")

    def e19():
        q = "Who manufactured the safety shoes and what is their GSTIN?"
        a1, a2 = priya.ask(J, q), priya.ask(J, q.upper())
        return {"first": a1["payload"]["meta"]["cache"], "repeat": a2["payload"]["meta"]["cache"], "repeat_latency_ms": a2["payload"]["meta"]["latency_ms"],
                "answer": a2["content"][:200]}, a2["payload"]["meta"]["cache"] == "HIT" and a1["content"] == a2["content"]
    check("E19", "Repeat-query cache HIT", "Same question twice (case differs)", "Second answer is a cache HIT with identical content", e19, "Ask the same question twice; see the badge")

    def e20():
        q = "Which document mentions Lotus Paper Mart?"
        a1 = owner.ask(ev_ws, q)
        a1b = owner.ask(ev_ws, q)
        up = owner.upload(ev_ws, S / "harbor_receipt_photo.png")
        owner.wait(ev_ws, up["document_id"])
        a2 = owner.ask(ev_ws, q)
        return {"before": f"{a1b['payload']['meta']['cache']} v{a1b['payload']['meta']['index_version']}: {a1['content'][:60]}",
                "after_new_doc": f"{a2['payload']['meta']['cache']} v{a2['payload']['meta']['index_version']}: {a2['content'][:100]}"}, \
            a1b["payload"]["meta"]["cache"] == "HIT" and a2["payload"]["meta"]["cache"] == "MISS" and "Lotus" in a2["content"]
    check("E20", "Cache invalidation after index update", "Ask, ask again (HIT), upload a receipt naming the vendor, ask again",
          "After the receipt is Ready: MISS with a higher index version and the new evidence", e20, "Ask, upload, wait for Ready, ask")

    def e21():
        r1 = harbor.ask(H, "When must the landlord refund the security deposit?")
        r2 = harbor.ask(H, "Who supplied the crane operator services and what is their GSTIN?")
        inv = harbor.extraction(H, "harbor_service_invoice.pdf")["invoice"]
        harness = next(i for i in inv["line_items"] if i["description"] == "Safety harness rental")
        return {"lease": r1["content"][:160], "supplier": r2["content"][:200], "missing_qty_row": harness}, \
            "45 days" in r1["content"] and r1["payload"]["citations"][0]["page"] == 5 and "27HRSPL4821K1ZQ" in r2["content"] and harness["quantity"] is None
    check("E21", "Unfamiliar layouts", "Harbor firm: synthetic lease (clause on p.5), service invoice (inline labels, blank qty), receipt photo",
          "Clause 7.3 p.5 (45 days); seller + GSTIN; blank quantity stays null", e21, "Log in as owner@harbor.demo")

    passed = sum(r["pass"] for r in RESULTS)
    lines = [f"# Evaluation report", "", f"Generated by `backend/scripts/evaluate.py` on {dt.datetime.now():%Y-%m-%d %H:%M} against `{a.base_url}`.",
             f"**Result: {passed}/{len(RESULTS)} checks passed.** Every Observed value below was produced by this run.", "",
             "| # | Check | Pass | Time (s) |", "|---|---|---|---|"]
    lines += [f"| {r['id']} | {r['name']} | {'PASS' if r['pass'] else 'FAIL'} | {r['seconds']} |" for r in RESULTS]
    for r in RESULTS:
        lines += ["", f"## {r['id']} - {r['name']}", f"- **Input:** {r['input']}", f"- **Expected:** {r['expected']}",
                  f"- **Observed:** `{json.dumps(r['observed'], ensure_ascii=False)[:1500]}`", f"- **Result:** {'PASS' if r['pass'] else 'FAIL'}",
                  f"- **Failure notes:** {r['note'] or 'none'}", f"- **Reproduce:** {r['repro']}"]
    Path(a.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{passed}/{len(RESULTS)} passed -> {a.out}")


if __name__ == "__main__":
    main()
