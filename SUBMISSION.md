# Submission — Practice Desk

| Item | Value |
|---|---|
| Live demo | https://browser-flux-sitemap-intimate.trycloudflare.com |
| Source (public) | https://github.com/Abhishek013-cr/practice-desk (commit: latest on `main`) |
| Demo password | Shared privately through the submission form (same for every demo account) |
| Live evaluation | [EVALUATION_REPORT_LIVE.md](EVALUATION_REPORT_LIVE.md): **21/21** checks passed against the live URL |
| Browser tests | `frontend/e2e` (Playwright): **4/4** passed against the live URL |
| Backend tests | `backend/tests` (pytest): 43 tests |
| Design docs | [HLD/](HLD/README.md) · [LLD/](LLD/README.md) |
| Requirement → code → test | [docs/REQUIREMENTS_CHECKLIST.md](docs/REQUIREMENTS_CHECKLIST.md) |
| Reviewer walkthrough | [docs/DEMO_WALKTHROUGH.md](docs/DEMO_WALKTHROUGH.md) |

## Demo accounts

| Login | Role | Can see |
|---|---|---|
| owner@northwind.demo | Owner, Northwind Accounting LLP | all 4 client workspaces |
| admin@northwind.demo | Admin, Northwind | all 4 client workspaces |
| priya@northwind.demo | Accountant, Northwind | Juniper Transit, Cedar Fulfilment, OCR & Recovery Lab |
| arjun@northwind.demo | Accountant, Northwind | Meridian Venue Works |
| unassigned@northwind.demo | Accountant, Northwind | nothing (access-denial demo) |
| client@juniper.demo | Client user | Juniper Transit only |
| owner@harbor.demo, ben@harbor.demo | Harbor Ledger Partners (second firm) | Harbor Retail Co |
| solo@mehta.demo | Solo practice owner | Lotus Cafe |

## Five-minute tour
1. Log in as `priya@northwind.demo` → **Juniper Transit** → *Ask questions*: "Who supplied our steel stock, timber and safety shoes?" → click a citation to open the original page with the passage highlighted; ask again to see **cache HIT**.
2. **OCR & Recovery Lab** → open the scanned invoice → *Transcription*, *Invoice data*, *Warnings & review* (handwritten "Recheck freight", unreadable mark flagged, total mismatch reported) → *Download JSON*.
3. **Cedar Fulfilment** → ask about the remedy for temperature-controlled shipments → the clause on a late page of the 24-page agreement, with the conflicting notice period shown.
4. Log in as `arjun@northwind.demo` and ask the same steel question in Meridian (different answer); log in as `unassigned@northwind.demo` or `owner@harbor.demo` and paste a Juniper link → denied.

## Hosting
The live demo runs the same code as the Docker image (API + background worker + React UI) against a managed **Neon PostgreSQL** (pgvector), published through a Cloudflare tunnel (`scripts/serve_public.ps1`). The Docker image and a one-command Hugging Face Space deploy (`scripts/deploy_hf_space.py`) are included; see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
