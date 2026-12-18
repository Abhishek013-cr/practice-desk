# Requirements checklist (audit against the assignment brief)

Legend: **Done + tested** = implemented and verified by an automated test or the evaluation run · **Done** = implemented and checked manually · **Blocked** = needs the candidate's accounts.
Tests: `backend/tests/*` (pytest, 43), `scripts/evaluate.py` (E1–E21, see EVALUATION_REPORT.md), `frontend/e2e/workflows.spec.js` (Playwright, 4).

## Firms, users and client workspaces
| Requirement (brief) | Status | Where | Evidence |
|---|---|---|---|
| Firm = tenant, isolated from other firms | Done + tested | access.py, all queries filter firm_id | test_access `test_e16…`, E16, e2e "another firm" |
| Solo accountant can create a one-person practice | Done + tested | POST /firms `{solo}` | UI onboarding; API test creates firms |
| Owner/admin create client workspaces, assign accountants | Done + tested | routers/firms.py | test_access (accountant cannot create), Members UI |
| Accountants switch among assigned clients | Done + tested | Layout client switcher, accessible_workspaces | test_assigned_accountant…, e2e |
| Client users upload/chat only in their workspace | Done + tested | role `client` + assignment | test_client_user_restricted… |
| Seeded memberships | Done | scripts/seed_demo.py | used by evaluation |
| Signing up grants no access to another firm | Done + tested | register creates no membership; invites email-bound | test_signup_grants_no_firm_access, test_invitation_code_is_bound_to_email |
| Batches; up to 50 PDFs per workspace; PNG + JPEG | Done + tested | services/documents.py limits | test_processing, README limits |
| Active firm and client clear in UI | Done | Layout header + "Active:" bar | e2e checks `active-context` |
| Server-side enforcement for files, status, extracted data, chat history, search, exports, citation links | Done + tested | access.py + per-route checks | test_e16/e17, chat privacy test, citation tampering → 404 |
| Switching clients doesn't reuse previous client's chat context | Done + tested | sessions bound to (user, workspace); Chat resets on switch | test_chat_history_is_private_and_workspace_bound |
| Onboard new clients/vendors without code changes | Done + tested | generic extraction; unfamiliar layouts | E21, test_e21_* |

## 1. Extraction
| Requirement | Status | Where | Evidence |
|---|---|---|---|
| Accept PDF, PNG, JPEG; 24-page agreement | Done + tested | pages.py | E6, test_e18 (24 pages) |
| Don't assume demo layouts | Done + tested | generic layout/invoice rules | E21 (service invoice, receipt photo, lease) |
| Documented input limits; reject unsupported/oversized/unreadable clearly | Done + tested | documents.py, README "Input limits" | test_rejects_unsupported…, E13 |
| Page-by-page transcription in reading order | Done + tested | layout.py XY-cut | Transcription tab; reading-order checks during development |
| Column order, header/row/total relationships preserved | Done + tested | tables + `Header: value` rows | test_e5 (173 rows, ordered, header), E5 |
| Scanned + mixed pages, readable handwriting | Done + tested | ocr.py, pages.py mixed path | E2, E3, test_e4 (Recheck freight), mixed receiving log |
| Ambiguous/illegible → flag, don't guess | Done + tested | review flags, `[illegible]`, `ocr_candidate` withheld | test_e2_e3_e4 (unreadable_mark) |
| Invoice: vendor, number, date, currency, line items (desc, qty, unit price, amount), total | Done + tested | invoice.py | E1, test_e1 |
| Missing ≠ zero | Done + tested | nulls | test_e21_unfamiliar_service_invoice (blank qty → null) |
| Report total mismatch, don't correct | Done + tested | reconcile() | E4 (75.00), test_e2 (10.00) |
| Doc id + 1-based page + bbox / text anchor for every field, row, flag | Done + tested | pipeline anchors | test_e18_every_field…, E18 |
| Inspectable transcription, structured data, warnings; JSON export / documented API | Done + tested | DocumentDetail.jsx, /extraction?download, LLD/06 | E18, e2e inspection test |
| Explain clean vs dense vs difficult; when OCR runs; failure handling | Done | LLD/07, README | – |

## 2. Background processing and recovery
| Requirement | Status | Where | Evidence |
|---|---|---|---|
| Stable id returned without waiting | Done + tested | 202 upload | test_e15_upload_is_acknowledged_immediately… |
| Queued / Processing / Ready / Failed; extraction vs indexing failure visible | Done + tested | documents.status + stage statuses + error_stage | test_bounded_retries (indexing), E13 (extraction) |
| Previously indexed docs searchable during processing; new doc searchable when ready | Done + tested | status/generation filter | test_e9_e10, E9, E10 |
| No incomplete index served | Done + tested | generations + atomic publish | test_e14 (partial rows invisible) |
| Same bytes → no duplicate searchable records | Done + tested | UNIQUE(workspace, sha256) | test_e11, E11 |
| Same filename, new bytes → new document | Done + tested | identity = hash | test_e12, E12 |
| Retry safe even after partial writes | Done + tested | cleanup of unpublished generation | test_e14, E14 |
| Broken file / failed step doesn't block others | Done + tested | permanent failure, separate jobs | test_e13, E13 |
| Safe recovery demo (simulated transient error) | Done + tested | fault injection | test_e14, E14, test_bounded_retries_then_manual_retry |
| Document persistence, retry limits, what survives restart; no infinite loop | Done + tested | LLD/05; max 3 attempts; lease recovery | test_e15_restart_recovery…, test_bounded_retries… |

## Architecture for thousands of accountants (HLD)
| Requirement | Status | Where |
|---|---|---|
| Assumptions: active users, inflow, query traffic | Done | HLD/02 |
| What scales separately | Done | HLD/02 diagram + table |
| Detect growing backlog / slower queries | Done (signals implemented: queue age, counts, latency, cache stats) | HLD/02, /api/firms/{id}/ops |
| Bound OCR so one firm can't starve others | Done + tested (per-firm cap, fair ordering) | jobs.py, test_fair_scheduling… |
| Slow/unavailable OCR or model dependency | Done (implemented + documented) | HLD/02, LLD/11 |
| Storage, indexing, cost trade-offs | Done | HLD/01, HLD/02 |
| Deploy a working prototype | Done + tested | Live at the URL in SUBMISSION.md: API + worker + UI against Neon PostgreSQL (pgvector), public via Cloudflare tunnel (`scripts/serve_public.ps1`); Docker image + one-command HF Space deploy (`scripts/deploy_hf_space.py`) also provided | EVALUATION_REPORT_LIVE.md (21/21 against the live URL), Playwright 4/4 against the live URL |

## 3. Search and evidence
| Requirement | Status | Where | Evidence |
|---|---|---|---|
| Chat; ranked evidence only from Ready docs of the selected workspace in the authorised firm | Done + tested | search.py SCOPE | test_access, test_e9 |
| Answer + supporting passage + parent section/context + navigable doc/page citation | Done + tested | citations with section/context/bbox; PageViewer | test_e6, test_e18, e2e citation modal |
| One document or all Ready documents | Done + tested | document filter | test_single_document_filter |
| Separate bill-to, seller, manufacturer, GST registrant; don't infer relationships/GSTINs | Done + tested | answer_roles GSTIN rule | test_e7, E7, Lockstep "GSTIN not established" |
| Buried clause found despite similar early terms; clause-level match + context; not whole agreement | Done + tested | chunks ≤700 chars, IDF coverage | test_e6 (page 13, < 1000 chars), E6 |
| "Not found in the indexed documents" | Done + tested | answerability rule | test_e8 (3 questions), E8 |
| Conflicts/amendments: show both citations and why | Done + tested | conflict detection + precedence | test_e6 (30 vs 14 days), Cedar notice test |
| Reuse one repeatable step; show reuse vs fresh; scope; key; size/TTL; invalidation on index/filter/model change; no stale evidence | Done + tested | cache.py, chat.py meta, LLD/08 | test_e19_e20 (HIT, filter MISS, other workspace MISS, index bump MISS), E19, E20 |
| Simple way to open original evidence | Done + tested | page image + Open original | e2e, E18 |

## What to demonstrate
| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | Text + scanned invoice: rows, reported total, handwritten/ambiguous note | Done + tested | E1–E4 |
| 2 | Long agreement clause not in opening pages + an unanswered query | Done + tested | E6, E8 |
| 3 | Upload while querying; new doc searchable; duplicate → no duplicate hit; bad file fails without disruption | Done + tested | E9–E13 |
| 4 | ≥6 repeatable checks incl. repeat-query reuse + how stale results are avoided; one limitation | Done + tested | EVALUATION_REPORT.md (21 checks), README limitations |
| 5 | Two firms, two+ workspaces in one firm; steel question in Juniper vs Meridian; denial for unassigned member and other firm; one firm queries while another processes | Done + tested | test_steel_question_differs…, E16, E17, E9 |

## Submission items
| Item | Status |
|---|---|
| Live demo link | Done — see SUBMISSION.md |
| Public GitHub repo + commit SHA | Done — https://github.com/Abhishek013-cr/practice-desk (SHA: latest commit on `main`) |
| Source, dependency setup, config example, README, API/output contract, test instructions, local commands | Done |
| HLD/ folder | Done |
| LLD/ folder | Done |
| Evaluation + implementation note | Done (EVALUATION_REPORT.md, README, LLD/07–09) |
| No credentials / personal data committed | Done (.env gitignored; demo password via env; fixtures and brief not committed) |
