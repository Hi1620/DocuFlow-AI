# DocuFlow AI — Final Project Audit

> Historical snapshot from an earlier audit. Its setup, browser-verification, and submission-status statements may be superseded; see [FINAL_SUBMISSION_CHECKLIST.md](FINAL_SUBMISSION_CHECKLIST.md) for the current status.

**Audit date:** 2026-12-10  
**Scope:** Assignment compliance, implementation evidence, isolated automated tests, safe local service checks, documentation and submission readiness.

## Safety and evidence limits

No product code, configuration, credentials, database records, or uploaded documents were modified or read during this audit. Python tests use the autouse `tests/conftest.py` fixture, which redirects `DOCUFLOW_DATA_DIR` to a temporary directory. The in-memory workbook check used only fictional bundled sample data. No paid API was called and no new Ollama inference was started. The real local Ollama tags endpoint was checked and returned HTTP 200 with `qwen2.5:1.5b` listed.

Existing worktree changes predate this audit. The only file created for this audit is this report.

## A. Executive summary

**Overall readiness: Not Ready for final assignment submission.**

DocuFlow AI implements a coherent local-first purchase-order workflow, enforced human approval, tenant-scoped accounts, professional four-sheet workbooks, and a weekly productivity report. The current Python and frontend checks are green. However:

1. The weekly report's operational hours are estimates extrapolated from a small benchmark, not per-order observed savings. The current production benchmark rows were not independently inspected in this audit.
2. Ten-business research, genuine customer feedback/outreach, a completed pilot, and a three-minute demonstration video are absent or unverified.
3. Current workbook sheet names and startup behavior conflict with several documents.
4. Generated benchmark workbooks label a fictional benchmark record “Approved” and “Authorized,” which could be confused with a business approval.
5. SQLite and retained API PDFs are not encrypted; automated PDF cleanup and production hardening are not implemented.

**Critical Day-2 acceptance:** human approval before business export is **PASS** by code and isolated workflow tests. Weekly hours saved is **PARTIAL**: the feature exists and distinguishes measured benchmark results from operational estimates, but actual company-wide weekly savings are not established.

## B. Assignment requirement compliance matrix

| Requirement | Existing implementation and verification | Status | Remaining action |
|---|---|---|---|
| Problem D: PO PDF-to-Excel | Local PDF-to-review workflow, validation, approval, history and workbook export; full suite and API workflow passed. See [README](../README.md), [problem statement](PROBLEM_AND_SOLUTION.md). | PASS for prototype | Validate against authorized real workflows only after privacy controls and pilot approval. |
| Startup and services | React/Vite, FastAPI, strict ports and startup scripts exist. Frontend typecheck/build passed. Ollama `/api/tags` returned 200. No current Ollama inference or full startup-conflict scenario was run. | PARTIAL | Isolated startup test matrix for healthy, absent and incompatible services. |
| Authentication and accounts | Role/session/CSRF/password and account tests exist; full 169-test suite passed. No current interactive sign-in was attempted. | PASS automated / browser PARTIAL | Current isolated browser walkthrough of roles, session expiry and recovery. |
| Organization and employee management | Organization, domain, role, employee and tenant-scope implementation and tests exist, including Manager/Officer workflow tests. | PASS automated | Validate usability with non-technical pilot users. |
| PDF processing | PyMuPDF reads text PDFs, checks malformed/empty/encrypted PDFs, and detects image-only documents. Local deterministic parser precedes Qwen when fields remain ambiguous/missing. Sample fixtures cover varied layouts and totals. OCR is absent. | PARTIAL | OCR or explicit exclusion of scanned purchase orders; evaluate representative layouts before production. |
| AI architecture/reliability | Local Qwen primary; optional Gemini emergency fallback requires explicit config/org/document authorization. Fallback, malformed output, timeout and quota behavior have tests. Gemini was not called. No RAG, embedding or vector-store packages/code were found; Copilot uses an allowlisted intent router and read-only services. | PASS for stated prototype architecture | Re-run local inference only when memory permits; test fallback only with safe mocked/fictional data. |
| Human approval and export restriction | Current revision, reviewer, blocking validation, authenticated approver, role/scope, password/consent/signature-or-seal and authorization are checked before export. Pending/rejected/stale/unauthorized export denials are tested. End-to-end API path passed. | PASS | Keep approval enforcement server-side; no bypass found in reviewed export routes. |
| Excel workbook | Four sheets verified: PO Summary, Purchase Order Data, Product Analysis, Validation and Audit. Fictional workbook opens with OpenPyXL; formula-like text is explicitly written as a string. Workbook has a chart and styling. In-memory generated workbooks have **zero formula cells**; values are exported as validated numbers/text, not live Excel formulas. | PARTIAL | Decide whether spreadsheet formulas are required; clarify benchmark approval labeling; test exact widths/print settings and Excel desktop compatibility. |
| Blank and benchmark workbook identity | Blank template is labelled `Template`. Benchmark workbook is clearly tied to a fictional sample/benchmark organization but its summary also says `Approved` and `Authorized`. | PARTIAL | Make benchmark-only status unmistakable and not equivalent to business authorization. |
| Weekly hours-saved reporting | Current/previous/custom weeks, IST boundaries, organization scoping, paired measured results, trend, negative savings, and separate operational estimates are implemented and covered by tests. | PARTIAL | Collect/confirm real, comparable manual timing and explain that current operational figures are estimates—not observed per-order savings. |
| Benchmark evidence | Project documentation reports a paired PO 01 result: manual 229.497 s, AI-assisted end-to-end 82.059 s, savings 147.438 s / 64.24%. Historical docs also describe another incomplete AI attempt. Live benchmark tables were not read in this audit. | PARTIAL | Verify the current pair’s provenance/time basis via an approved read-only aggregate check; retain the incomplete run as excluded. |
| Copilot | Super Admin-only, read-only and allowlisted; tests/docs describe prompt-injection, credential and mutation rejection. No live Copilot conversation was tested in this audit. | PARTIAL | Test authorized and denied prompts in an isolated browser/API setup. |
| Frontend workflows | React login route rendered in the shared browser earlier; build/typecheck passed. Complete current browser walkthrough of all requested pages was not performed. Historical browser tests are documented in [AI log](AI_LOG.md), not repeated here. | PARTIAL | Isolated current-version Playwright/manual route and workflow walkthrough; verify console/network and responsive views. |
| Security/privacy | Tenant/session/CSRF controls have automated coverage. Tracked-path scan found no `.env`, database, PDF, private-key file or common API-key signature. SQLite and API-retained PDFs are unencrypted; API PDFs lack automated retention cleanup. No penetration test was run. | PARTIAL | Production storage encryption, retention/cleanup, deployment review and independent security assessment. |
| Business research/adoption | Problem statement, proposed adoption plan, outreach and customer-response drafts exist. Research and outreach explicitly say none has occurred. Ten real Bengaluru businesses and verified public contacts are absent. | FAIL for those deliverables | Conduct permitted, sourced research and a supervised pilot; do not fabricate contacts or feedback. |
| Demo/submission package | No verified three-minute demo video/link was found. Documentation exists but contains stale workbook/startup instructions. | FAIL / PARTIAL | Produce a real demo and reconcile docs before submission. |

## C. Automated test results

| Command | Result |
|---|---|
| `.venv\Scripts\python.exe -m pytest -q` | **169 passed**, 0 failed, 0 skipped; 89.59 s. One Starlette/httpx TestClient deprecation warning. |
| `.venv\Scripts\python.exe -m compileall -q backend modules tests` | **PASS**, exit 0. |
| `.venv\Scripts\python.exe -m pip check` | **PASS** — no broken requirements. |
| `npm --prefix frontend run typecheck` | **PASS**. |
| `npm --prefix frontend run lint` | **PASS**, 0 errors; 2 Fast Refresh warnings in `ThemeProvider.tsx` and `toast.tsx`. |
| `npm --prefix frontend run build` | **PASS**, Vite production build completed. |
| `pytest -q tests/test_api.py::test_upload_processing_review_approval_and_excel_export` | **PASS**, 1 passed, 1 warning; isolated fictional API workflow. |

The full suite includes upload/review/approval/export, rejection, tenant isolation, auth/session/CSRF, benchmark and productivity calculations, AI failure handling, Gemini fallback policy, and Excel formula-injection regression cases. These tests use temporary SQLite databases and mocked AI where specified; they do not prove current real-model performance.

## D. End-to-end testing results

| ID | Scenario | Expected | Actual | Status / evidence |
|---|---|---|---|---|
| E2E-01 | Upload fictional PDF → process → edit/review/correct → attempt export before approval | Unapproved record denied | Workflow reached Awaiting Approval; export returned 409 | PASS — `test_upload_processing_review_approval_and_excel_export`. Extraction was mocked. |
| E2E-02 | Authenticated Manager authorization, password/consent and approval → export | Only approved current revision downloads | Approved, export returned valid XLSX; OpenPyXL verified the audit comment | PASS — same isolated test. |
| E2E-03 | Officer/Manager/Org Admin/rival org document access and approval | Organization/team access enforced; outsider denied | Test asserts queue visibility, officer restriction, cross-org 404 and export denial before approval | PASS — `test_manager_document_workflow.py`, included in full suite. |
| E2E-04 | Blank and benchmark workbook output | Four required sheets; no false business approval | Four sheets and chart present. Blank says Template; benchmark says Approved/Authorized. | PARTIAL — generated in memory from fictional sample; labeling risk remains. |
| E2E-05 | Browser end-to-end pages and download event | Current UI and downloads verified | Not re-run in a current isolated browser during this audit. Prior `AI_LOG.md` records an isolated 8011/5174 workflow but says browser download event was not captured. | NOT TESTED in this audit / historical evidence only. |

## E. Day-2 change request

1. **Mandatory human approval before Excel export — PASS.** Central export guard and database authorization checks reject pending, rejected, stale, invalidated and unauthorized records; isolated API and workbook tests pass.
2. **Weekly hours-saved report — PARTIAL.** It reports paired benchmark savings and a separately labelled operational estimate. The formula is explicit and negative savings are retained. The estimate applies a small fictional-sample benchmark mean to export-eligible approved documents; it is not measured timing for each live business document, and no new manual measurement was collected in this audit.
3. **Maintenance documentation — PARTIAL.** [MAINTENANCE.md](MAINTENANCE.md) documents backups, local AI and approval controls, but its startup instructions still present the unauthenticated Streamlit fallback as a default launch path. `start.bat` intentionally refuses that path unless explicitly opted in. It also retains old three-sheet export descriptions elsewhere in the docs.

## F. Security and privacy findings

- **High for production / Medium for prototype — local data at rest.** SQLite and retained FastAPI PDFs are not encrypted by the app. PDFs are retained for retry/preview and no automatic cleanup policy exists. See [README](../README.md) and [MAINTENANCE.md](MAINTENANCE.md).
- **Medium — optional unauthenticated Streamlit fallback.** It is disabled by default and requires explicit development opt-in/loopback binding, but must not be exposed or used for multi-tenant production.
- **Positive evidence:** automated tests cover session hashing/expiry/revocation, CSRF, role enforcement and tenant-isolated document/export paths. Reviewed SQL paths use bound parameters; no SQL injection was demonstrated. Export literal writing protects formula-like strings.
- **Secret hygiene check:** tracked filenames did not include `.env`, database, PDF, key or credential files; a signature scan of tracked source paths returned no common API-key/private-key matches. `.env` ignore rules are present. This bounded scan is not a full secret-scanner or deployment audit. No secret values were read or printed.
- **Not tested:** formal penetration testing, path-traversal fuzzing, comprehensive SQL injection testing, production HTTPS/proxy configuration, backup/restore on a separate copy, or log-retention review.

## G. AI reliability and performance

- **Architecture:** local PDF text extraction and conservative deterministic parsing first; Qwen 2.5 1.5B via Ollama for incomplete/ambiguous fields; optional, disabled-by-default Gemini emergency backup only after local failure and explicit backend, organization and document permission. Copilot is a deterministic/read-only allowlisted intent service; no RAG, embeddings or vector database were found.
- **Local availability:** Ollama tags endpoint returned HTTP 200 and listed `qwen2.5:1.5b` (986 MB). No inference was started during this audit. Earlier project diagnostics document severe memory headroom limitations and an allocation failure.
- **Fictional extraction evidence:** `benchmarks/ollama_sample_results.json` stores real historical local outputs for five fictional PDFs, each marked matched, with recorded request times 28.46, 16.04, 11.08, 18.09 and 19.51 seconds (mean 18.64 s). These are synthetic functional checks against coding-agent-authored expected JSON, not representative accuracy.
- **Manual benchmark:** project docs record 229.497 s manual vs. 82.059 s AI end-to-end (147.438 s / 64.24%). This audit did not read the current database, independently verify this record, or verify its timing provenance. Documentation also records a separate incomplete/unapproved AI attempt; it must not be counted.
- **Limitations:** no OCR for scanned/image-only PDFs, no new live inference, no real-world layout validation, no representative accuracy study. Gemini and paid APIs were not called. Do not extrapolate five synthetic PDFs or a single benchmark pair to company-wide claims.

## H. Business deliverables

| Deliverable | Status |
|---|---|
| Selected problem and proposed solution | Present in [PROBLEM_AND_SOLUTION.md](PROBLEM_AND_SOLUTION.md). |
| Architecture, setup, samples, limits, Day-2 request | Present in [README](../README.md), [CHANGE_REQUEST.md](CHANGE_REQUEST.md), [MAINTENANCE.md](MAINTENANCE.md). Export/startup sections need correction. |
| Benchmark methodology and honest AI log | Present; historical AI log includes model mistakes, test evidence and limits. |
| Ten real Bengaluru businesses with sources/contact routes | Missing. [BUSINESS_RESEARCH.md](BUSINESS_RESEARCH.md) explicitly says no independent research/interviews have been recorded. |
| WhatsApp/email drafts and 60-second demo script | No verified drafts/script found in the reviewed business docs. |
| Customer feedback and unhappy-customer response | Only an unsent, clearly labelled response draft. No customer feedback was collected. |
| Adoption/onboarding/pilot plan | Proposed four-week plan exists; no pilot/training/outreach has occurred. |
| Three-minute demonstration video/link | Not found or verified. |
| GitHub submission readiness | Current worktree contains many pre-existing modified and untracked files. Preserve and review these before staging/submission; this audit did not stage or commit anything. |

## I. Known bugs and risks

| Severity | Finding and evidence | Reproduction / expected vs actual | Recommended action |
|---|---|---|---|
| Medium | **Stale workbook docs.** [README](../README.md), [BENCHMARK_METHODOLOGY.md](BENCHMARK_METHODOLOGY.md), and [ADOPTION_PLAN.md](ADOPTION_PLAN.md) describe three legacy sheets. Current generated workbooks have four sheets. | Generate the current approved/template/benchmark workbook; docs still name Purchase Order, Product Items, Review Summary. | Update user-facing current workflow and benchmark docs; keep historical log entries clearly dated. |
| Medium | **Benchmark record appears approved.** In-memory benchmark workbook inspection confirmed `Approval status=Approved` and `Authorization status=Authorized`, despite being a benchmark fixture. | Generate a benchmark workbook from `po_01_standard.pdf`; it has enterprise sheets but an Approved/Authorized status. | Add prominent “BENCHMARK — NOT A BUSINESS APPROVAL” labeling and avoid synthetic authorization identities/statuses that resemble actual company authorization. |
| Medium | **Startup documentation/behavior mismatch.** [MAINTENANCE.md](MAINTENANCE.md) presents `start.bat`/plain Streamlit as a normal path; `start.bat` explicitly exits unless development opt-in is set. Current [start_react.bat](../start_react.bat) exits on an incompatible API on port 8000 before starting Vite, while earlier [AI_LOG.md](AI_LOG.md) says React should start despite such an API. | Occupy port 8000 with a non-DocuFlow API and run `start_react.bat`: it reports the conflict and exits; React does not start. This exact conflict case was inspected, not executed in this audit. | Decide intended failure mode, align launcher and docs, then test on isolated ports. Never terminate unknown processes automatically. |
| Medium | **Savings are not live per-document measurements.** [productivity.py](../backend/services/productivity.py) computes measured savings from confirmed benchmark pairs and estimated savings from average pair savings × currently export-eligible documents. | Select a period with no completed pair: measured data is unavailable; estimates depend on historical pair baseline. | Preserve explicit estimate labels and collect comparable real manual/AI observations before claiming operational hours saved. |
| Medium | **Production data protection gap.** SQLite and persisted API PDFs are unencrypted and PDFs lack automatic expiry. | Documented architecture; no penetration test performed. | Do not use confidential customer documents until approved storage, encryption, retention, backup and access controls are in place. |
| Low | **No spreadsheet formulas.** In-memory workbook inspection found zero formula cells; totals/share are exported as values. | Inspect formula cell types on generated template/benchmark workbook. | Confirm formulas are not a requirement; if they are, add safe formulas and focused regression tests. |
| Low | **Tooling warnings.** Full test suite emits one Starlette/httpx deprecation warning; ESLint reports two Fast Refresh warnings. | Re-run commands in section C. | Track dependency compatibility and warnings; neither currently fails validation. |

No application fixes were made during this audit.

## J. Final submission checklist

- [ ] Reconcile workbook sheet names in README, benchmark methodology and adoption docs.
- [ ] Make benchmark workbooks unmistakably non-business records; avoid fictional “Authorized” representation.
- [ ] Resolve startup documentation and incompatible-port behavior; retest both paths safely.
- [ ] Validate the existing benchmark pair and timing basis without exposing document contents; collect a genuinely comparable baseline if required.
- [ ] Complete real business research with sources and public contact routes; do not invent companies or contacts.
- [ ] Obtain actual feedback with permission; record the customer response only if received.
- [ ] Prepare outreach drafts and a short demo script; do not contact people without user approval.
- [ ] Record authorized pilot onboarding and training; keep existing spreadsheet fallback.
- [ ] Record a real three-minute demonstration video/link.
- [ ] Run current isolated browser walkthrough across roles/pages, API failures, downloads and responsive layout.
- [ ] Decide storage encryption, retention/cleanup, backup and production deployment controls before real customer data.
- [ ] Review pre-existing worktree changes and stage only intended submission files.

### Manual benchmark instructions

Use the same bundled fictional PDF for both measurements. For the manual run, start timing before opening/entering data, transcribe every required field and line into the blank template, verify against the PDF, save the workbook, then stop timing. Record whether the measure is elapsed wall-clock or active work; do not mix the two. For the AI run, include upload, extraction, human checking/corrections, approval and workbook generation through completion. Pair only completed runs with the same sample and equivalent fields. Do not enter guessed durations or present a test fixture as a human measurement.

## K. Evidence-based project readiness scores

Scores reflect implemented scope, executed tests, evidence quality and known risk; unverified behavior is not awarded full credit.

| Area | Score / 100 | Basis |
|---|---:|---|
| Business problem alignment | 85 | Focused PO workflow and scoped local-first solution; no verified company research. |
| Functional completeness | 78 | Core flow and tenant/account features tested; OCR and complete current browser coverage absent. |
| AI implementation | 72 | Historical real local sample outputs and robust mocked failure tests; no current inference or representative accuracy. |
| Human approval workflow | 92 | Central guards and isolated role-based end-to-end regression evidence. |
| Weekly productivity reporting | 58 | Implemented calculations/tests, but operational values are estimates and baseline evidence is limited. |
| Security and privacy | 65 | Strong application-level controls; unencrypted local storage/retention and no formal penetration review. |
| UI and usability | 70 | React build/typecheck and prior browser evidence; current comprehensive route/usability walkthrough absent. |
| Testing | 94 | 169 tests, compile, pip check, lint, typecheck and production build pass; browser/model limitations remain. |
| Documentation | 62 | Broad documentation exists, but important current sheet/startup statements are stale. |
| Customer adoption/go-to-market | 20 | Proposed plan only; no research, outreach, feedback, pilot or verified demo video. |

## L. Final recommendation

- **Does DocuFlow AI address Problem D?** Yes, as a tested prototype for local-first PO PDF review and export.
- **Does it satisfy both Day-2 requirements?** Mandatory human approval: **yes**. Weekly hours-saved: **partially**; honest measured/estimated reporting exists, but actual business-wide weekly savings are not established.
- **Ready for submission?** **Not yet.** Missing business deliverables and demo evidence, stale documents, and unresolved benchmark representation are material.
- **Fix immediately:** update workbook/startup documentation; make benchmark status clearly non-business; confirm benchmark pair evidence; distinguish estimated from measured operational savings.
- **Future improvements:** OCR, representative layout evaluation, encrypted storage/retention controls, password recovery, production hardening.
- **Requires owner involvement:** conduct authorized manual timing and pilot, confirm the timing basis/business acceptance of estimate methodology, collect genuine customer feedback, approve contact research/outreach, and record the demo.

This report distinguishes executed tests from code inspection and prior historical browser/model notes. No paid services, private production documents, credentials, or live database rows were used in this audit.
