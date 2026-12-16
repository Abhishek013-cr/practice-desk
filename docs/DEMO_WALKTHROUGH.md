# Reviewer demo walkthrough (~15 minutes)

Use two browser windows (or a normal and a private window): each tab keeps its own session. The demo password is provided privately.

## 0. Sign up isolation (1 min)
1. *Create an account* with any email → you land on "Set up your practice": a new account sees no firm. Create a **solo practice** → you are its owner with no clients yet. Create a client workspace.

## 1. Juniper Transit — extraction, handwriting, discrepancy (window A: `priya@northwind.demo`)
1. Firm home shows only Priya's assigned clients (Juniper, Cedar, OCR & Recovery Lab) — **Meridian is not listed**.
2. Juniper → Documents → `02_timber_handwritten_scan.pdf`:
   * *Invoice data*: vendor Cedarline Timber Company, CT-205, 2026-12-02, INR, 24 rows; reported total **273,877.48 kept as printed**; warning: subtotal 232,036.00 + IGST 41,766.48 = 273,802.48, **difference 75.00**.
   * *Parties & GSTIN*: supplier GSTIN 05DEMOX0205T1ZX → click `p.1` to see the highlight on the scan.
   * *Warnings & review*: "Recheck freight - hold for review" (handwritten, page 2); page-1 overlapping note partly read and the rest flagged as a pen mark not transcribed.
   * *Processing log*: queued → processing → extracted (OCR pages 1, 2) → ready.
3. Ask / Chat: `Who supplied our steel stock, timber and safety shoes? What GSTIN is listed for the timber supplier?`
   → Northforge Steelworks / Cedarline Timber Company / Dockstep Industrial Footwear; GSTIN 05DEMOX0205T1ZX. The note explains that Dockstep (seller) and Lockstep (manufacturer) are different organisations. Click a `[n]` to open the original page with the highlight.
4. Ask the same question again → badge **cache HIT**.

## 2. Meridian — supplier vs manufacturer (window B: `arjun@northwind.demo`)
1. `Who supplied our steel, who manufactured it, and what GSTIN belongs to the manufacturer?`
   → Seller Rivetlane Metals Distribution (GSTIN 05DEMOX0071R1ZX, invoice); manufacturer Arcbeam Rolling Works, GSTIN **05DEMOX0105A1ZX from the GST registration scan** — separate citations.
2. Compare with window A asking `Who supplied our steel?` in Juniper → Northforge Steelworks: different clients, different evidence.
3. `Which invoice does the credit note refer to?` → CN-RM-071 → RM-071, linked to the indexed invoice.
4. Documents → `04_GST_sectionwise_invoice_register.pdf` → *Tables*: 173 rows over 7 pages (B2B, CREDIT negatives, AMEND, B2C). Ask `What is the taxable value for invoice MVW-0514 in the register?` → its three tax lines.

## 3. Cedar — buried clause, no-answer (window A)
1. `What is the claim deadline for a delayed temperature-controlled shipment? Does the service notice state a different deadline, or does the agreement supply it?`
   → **14 calendar days, clause 13.2 on page 13**, which overrides the 30-day standard rule (clause 1.2, page 1, shown with its citation); the notice "does not change or state the filing deadline".
2. Click `[1]` → page 13 with the clause highlighted, section path and surrounding context.
3. `Who signed the agreement on behalf of Bluefen Logistics?` → **Not found in the indexed documents.**

## 4. Background processing and recovery (window A, OCR & Recovery Lab)
1. Upload `03_scanned_invoice.png` again → **duplicate** (no new record). Upload any different file renamed to an existing name → accepted as a new document.
2. Upload `corrupted_invoice_expected_failure.pdf` → **Failed (extraction)**: "The PDF is damaged or truncated…", 1 attempt; other uploads continue.
3. Choose *Demo: indexing fails once after partial write* and upload a PDF (e.g. the 24-page agreement into a new workspace) → status shows a retry ("Last attempt failed… retrying automatically") → Ready; Processing log shows `retry_scheduled` and `extraction_reused`; published chunks = chunk rows.
4. *Demo: indexing fails until retries exhausted* → Failed after 3/3 attempts → **Retry** button → Ready.
5. While a large upload is Processing, ask questions about Ready documents in the same and in another firm (window B) — answers arrive immediately; the new file is used once Ready (cache MISS, higher index version).

## 5. Access control (window B)
1. Log in as `unassigned@northwind.demo` → "No client workspaces available"; paste the Juniper URL from window A → "You do not have access to this client workspace".
2. Log in as `owner@harbor.demo` (other firm) → same denial for Juniper links; Harbor Retail Co shows its own documents (lease clause 7.3 on page 5: `When must the landlord refund the security deposit?`).
3. `client@juniper.demo` (client user) → only Juniper; can upload and chat; cannot manage members.
4. Owner (`owner@northwind.demo`) → *Members & access*: invite (code shown once, bound to the email), assign/unassign workspaces, change roles; processing & cache signals panel.

## 6. JSON export
Any document → *Export JSON* → schema in `LLD/06_output_schema.md` (anchors with document id, 1-based page, bbox and verbatim text for every field, row and flag).
