# DocuFlow AI — Intelligent Document Automation

**Less data entry. More business.**

A local-first AI-powered purchase order processing platform designed to reduce repetitive data entry, prevent financial errors and simplify business operations while keeping humans in control.

**Developed by:** Vikas Kumar  
**Assignment:** NiyamKavach AI Labs — Problem D: AI Adoption in a Company

## Project demonstration

[Watch the DocuFlow AI demonstration video](https://drive.google.com/file/d/1oqu0q6z25jeYIO-TzQl6fLy6osAdOyoh/view?usp=sharing)

The demonstration covers employee document processing, manager approval, AI-assisted review, Excel generation, administrative monitoring and weekly productivity reporting.

## Business problem

A fictional 50-person export company manually transfers information from purchase orders, invoices and emails into Excel.

This creates challenges such as repetitive data entry, incorrect financial information, employee workload and concerns about AI accuracy and data privacy.

DocuFlow AI focuses its initial implementation on text-based PDF purchase orders.

## Proposed solution

DocuFlow AI converts purchase orders into structured business information using deterministic parsing and local AI.

Employees verify extracted information, managers authorize the current document revision, and approved information is exported into Excel.

Business owners can monitor document activity and weekly productivity.

## Key features

- Automated purchase order extraction.
- Local-first AI processing using Ollama and Qwen.
- Optional permission-controlled Gemini backup.
- Financial validation and duplicate detection.
- Editable human review and correction history.
- Employee, Manager, Organization Admin and Super Admin roles.
- Mandatory human approval before Excel export.
- AI-assisted manager recommendations.
- Internal signature and company seal authorization.
- Four-sheet structured Excel reports.
- Weekly productivity and time-saving reports.
- Super Admin business assistant.
- Controlled backend recovery and retry mechanisms.

## Measured business impact

| Metric | Recorded result |
|---|---:|
| Manual processing | 229.5 seconds |
| AI-assisted processing | 82.1 seconds |
| Time saved | 147.4 seconds |
| Time reduction | 64.2% |

These results come from one fictional paired benchmark conducted before the final authorization workflow. They do not establish guaranteed customer savings or production-wide performance.

## Day-2 customer change request

The customer requested:

> Nothing the AI extracts may go into the sheet until a person approves it. And show me, the owner, a weekly count of the hours it saves.

The prototype addresses this through:

- Mandatory saved human review.
- Authorized manager approval.
- Current-revision validation and authorization.
- Backend-controlled Excel export restrictions.
- Weekly measured and estimated productivity reporting.
- Organization-scoped reports and audit history.

AI recommendations remain advisory and cannot independently approve a document.

## Quick start

After completing the installation and first administrator setup described below, launch the application using:

```powershell
.\start_react.bat
```

Application: http://127.0.0.1:5173

API documentation: http://127.0.0.1:8000/docs

The application runs locally. No paid AI subscription is required for its default workflow.

## Architecture and technology

- **React, TypeScript, and Vite:** authenticated employee, Manager, Organization Admin, and Super Admin workspace.
- **FastAPI:** session authentication, role and organization authorization, document workflow, validation, status, reporting, and export APIs.
- **SQLite:** local users, organizations, document revisions, review/approval records, audit events, and benchmark measurements.
- **PyMuPDF and deterministic parsing:** local PDF text extraction and labeled-field/table parsing.
- **Ollama with Qwen 2.5 1.5B:** optional local suggestions when deterministic extraction is incomplete.
- **OpenPyXL:** formatted Excel workbook generation after approval.

```text
Browser (React/Vite :5173) -> Vite API proxy -> FastAPI (:8000) -> SQLite
                                                     |-> local PDF parsing
                                                     |-> Ollama (:11434), when needed
                                                     |-> gated four-sheet Excel export
```

The optional Gemini emergency backup is disabled by default and requires backend, organization, and per-document authorization. It is not required for local setup.

## Workflows by role

- **Officer / employee:** upload a text-based purchase order, follow processing status, compare suggestions with the original PDF, correct and save a review, and submit it for approval.
- **Manager:** review the current revision, resolve blocking validation issues, and approve or reject with the required authorization. The advisory Review with AI tool does not approve or change document fields.
- **Organization Admin:** manage organization employees and review organization-scoped workflow and productivity reports.
- **Super Admin:** manage organizations and authorized platform-level administration and reports.

The document flow is **Upload → Process → Review and save → Validate → Awaiting Approval → Approve/Reject → Excel export**. Pending, rejected, stale, unauthorized, or validation-blocked purchase orders cannot be exported as approved records.

## Screenshots and demonstration

The recorded application demonstration shows the actual DocuFlow AI workspace using fictional purchase order data.

[Watch the application demonstration](https://drive.google.com/file/d/1oqu0q6z25jeYIO-TzQl6fLy6osAdOyoh/view?usp=sharing)

No real customer documents or confidential business information were used.
## Fresh Windows setup

### Prerequisites

- Windows 10 or 11, with Git and PowerShell.
- Python 3.12 x64 and the Python launcher (`py`); install from [python.org/downloads/windows](https://www.python.org/downloads/windows/) and include the launcher.
- Node.js 20.19+ or 22.12+ and npm (the supported Vite runtime range); install from [nodejs.org](https://nodejs.org/en/download).
- Ollama for local AI suggestions. Install it from [ollama.com/download](https://ollama.com/download).

Confirm the Python and Node.js launchers are available in PowerShell:

```powershell
py -3.12 --version
node --version
npm --version
```

### Install dependencies

From the repository root in PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm --prefix frontend install
```

### Install the local model

Start Ollama, then download the configured model:

```powershell
ollama pull qwen2.5:1.5b
ollama list
```

Local AI is optional for the application to start. When Ollama or available memory is insufficient, an employee can continue with manual review where the workflow permits; no AI result is treated as approval.

### Create the first administrator

Create the local database and first platform administrator. The command prompts for the password without echoing or placing it in shell history:

```powershell
.\.venv\Scripts\python.exe -m backend.cli.create_admin
```

The command refuses to create a second initial administrator. If an administrator already exists, sign in with that account instead.

### Start the application

After installation and initial administrator setup, start the API and frontend with one command:

```powershell
.\start_react.bat
```

Open **http://127.0.0.1:5173** and sign in. FastAPI uses **http://127.0.0.1:8000**; its local API documentation is at **http://127.0.0.1:8000/docs**. `start_react.bat` does not terminate an unknown process if the API port is occupied. No hosted deployment URL is provided.

To run tests and frontend checks, see [Testing](#tests). For backup, recovery, troubleshooting, and known limitations, see [docs/MAINTENANCE.md](docs/MAINTENANCE.md).

After signing in as an administrator, create each client organization from **Organizations**, then create the client account from **Client Management** and assign that organization. Use an initial password of at least 12 characters with uppercase, lowercase and a number, and share it with the client through your organization's approved secure channel. Client accounts require an organization and can only access that tenant’s documents, uploads, processing jobs, corrections, approvals, exports, analytics and benchmark records.

## Enterprise organization accounts

The platform supports **Super Admin**, **Organization Admin**, **Manager**, and **Officer** access roles. Super Admins manage organizations and allowed email domains. Organization Admins manage employees and monitor their organization; Managers monitor their assigned employees and review/approve documents; Officers upload, process, correct, and submit documents, and see their own work and analytics. These permissions are checked by FastAPI, not inferred from an email prefix or selected login role.

Create an organization before adding employee accounts. Configure its unique organization code and exact corporate email domains (for example `fedx.test` for a fictional local demo). Domain matching is normalized and exact: a subdomain or lookalike is not implicitly allowed, personal email providers are rejected, and an email domain never creates an account or grants a role. A domain cannot be assigned to multiple organizations. Use reserved `.test` addresses such as `admin01@fedx.test` in local demos; the app does not send account emails.

Employee accounts store an immutable employee ID, full name, corporate email, organization, department, designation, role, reporting manager, status, optional profile image, and last login. Employee IDs are generated once and remain unchanged by profile edits. Organization Admins can create, edit, activate, and deactivate employee accounts from the Employee Directory. Super Admins can add an employee from the selected organization's Employees panel; the organization is preselected and the role, email domain, and account status are validated by the API. New employee accounts receive a temporary password and must change it at first sign-in. Deactivation, email/domain changes, and organization status changes revoke affected sessions.

The SQLite migration is additive. Existing `admin`/`client` database roles are retained for compatibility while the effective enterprise role is stored separately; existing accounts are not automatically promoted. Legacy documents retain a null employee owner rather than being attributed to a guessed user. New document uploads use the authenticated actor and organization; repeated review, approval, and export activity is recorded as separate events.

The employee dashboard shows personal identity, document metrics, activity, pending work, recent documents, and processing history. Organization monitoring includes employee search/filtering, per-employee workflow counts, processing duration, last login, and activity. Managers are limited to assigned employees; organization administrators are restricted to their organization; Super Admin monitoring is explicitly authorized.

Production HTTPS deployments should set `DOCUFLOW_ENV=production` and configure `DOCUFLOW_CORS_ORIGINS` to the exact trusted frontend origins. Cookies are HttpOnly for sessions, SameSite=Strict, Secure on HTTPS/production, and expire after eight hours. State-changing requests require the CSRF token cookie and matching `X-CSRF-Token` header. Do not set `DOCUFLOW_COOKIE_SECURE=0` in production.

The unauthenticated Streamlit fallback is disabled by default; `start.bat` does not launch it. For trusted loopback-only development, explicitly opt in:

```powershell
$env:DOCUFLOW_ENV = 'development'
$env:DOCUFLOW_ALLOW_UNAUTHENTICATED_STREAMLIT = '1'
$env:STREAMLIT_SERVER_ADDRESS = '127.0.0.1'
.\.venv\Scripts\python.exe -m streamlit run app.py --server.address 127.0.0.1
```

Do not expose the fallback to a network or use it for multi-client data. It shares the local database and has no login layer.

## API and frontend

The API uses cookie sessions and exposes login/logout/current-user/password-change routes under `/api/v1/auth`; administrator-only organization, client-account and audit endpoints are under `/api/v1/admin`. OpenAPI documentation is available at `http://127.0.0.1:8000/docs`; `/api/v1/health` is public for startup checks and all operational endpoints require authentication.

The existing local workflow remains available to authenticated clients:
Upload → Process → Review and save → Validate → Awaiting Approval → Approve/Reject → Excel export. Deterministic parsing remains first, Qwen is the local primary model when needed, and Gemini is only an explicitly authorized emergency backup. Server-side validation, role checks, approver password verification, explicit authorization consent and signature/seal requirements remain in force.

The Vite API proxy defaults to port 8000. For a separate local test API, set `DOCUFLOW_API_PROXY_TARGET` before starting Vite.

Run frontend checks separately:

```powershell
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend run build
```

Frontend TypeScript, ESLint, production build, and the full Python test suite were re-run for enterprise accounts; see [docs/AI_LOG.md](docs/AI_LOG.md) for the exact results, warnings, and browser-validation status.

Document processing runs in one background worker per API process. A cross-process file lock also serializes AI inference with the Streamlit process. Poll `/api/v1/documents/{id}/status` for real stages, elapsed time and measured durations; repeated process requests do not start a second job. Local requests use `LOCAL_AI_TIMEOUT_SECONDS` (default 30 seconds; the legacy `DOCUFLOW_OLLAMA_TIMEOUT_SECONDS` is used when the new variable is unset). Failures preserve the staged PDF and locally extracted fields for retry or manual completion. Gemini is never called unless the backend backup is enabled and both organization and per-document permission are recorded.

Main route groups are `/api/v1/system`, `/api/v1/dashboard`, `/api/v1/documents`, and `/api/v1/benchmarks`. Document history supports filtered, sorted pagination; previews render only when requested. Excel export is available only after the current revision is approved. Benchmark records continue to use their separate existing tables and timing/accuracy methodology.

The authentication phase adds Argon2id hashes, hashed random session tokens, CSRF checks, eight-hour expiry, revocation on logout/password change/deactivation, database-backed login throttling, backend role checks and an audit log. See [docs/AI_LOG.md](docs/AI_LOG.md) for exact security-test coverage and migration verification.

## Employee workflow

1. **Upload:** Select a text-based PDF purchase order (up to 20 MB). A compact file card shows its name, size, and page count. The preview stays collapsed and renders only after **View preview** is selected; only the chosen page is rendered.
2. **Review:** Locally parsed fields and, when needed, local-model suggestions appear beside the original PDF. Employees must confirm and save the review; changed documents require review again. Blocking validation issues prevent approval, and warnings require acknowledgement.
3. **Approval:** Managers can request the deterministic, source-evidence-based Approval Assistant. Its advisory recommendation is revision-bound and audited; it never changes fields or makes a decision. A permitted approver must still verify their password and explicitly consent to the saved signature and/or company seal. Human approval is always required.
4. **Export:** Only the currently approved, validation-clear revision with a current matching authorization can produce an `.xlsx` workbook. The backend applies this check to API, Streamlit and history downloads. The workbook contains **PO Summary**, **Purchase Order Data**, **Product Analysis**, and **Validation and Audit** sheets.

An exact PDF duplicate opens its existing record. A matching buyer and PO number prompts the employee to open the existing record or explicitly continue as a revised purchase order. Editing an approved record creates a new revision and requires another review and approval. Rejected records cannot be exported.

## Workspace interface

The Streamlit workspace uses a compact local-first navigation shell and shared business styling. Dashboard KPIs and charts are derived from saved operational records, and show empty states rather than sample statistics when there is no data. Document History retains search, status/date filters, sorting, correction/revision history, review continuation, and approved-workbook download; long result lists are paginated. Business Analytics separates operational metrics, the fictional Benchmark Lab, and editable Business Impact projections into tabs. Help Center guidance is organized into short expandable sections. The upload/review/export workflow and collapsed PDF preview remain in place.

## Local database and privacy

Extracted data, revisions, line items, correction history, review decisions, and activity history are stored in SQLite at:

```text
%LOCALAPPDATA%\DocuFlowAI\data\docuflow.db
```

This default is outside the workspace and OneDrive. Set `DOCUFLOW_DATA_DIR` to use another local folder. Streamlit does not retain uploaded PDFs. The FastAPI backend retains uploaded PDFs under `%LOCALAPPDATA%\DocuFlowAI\data\uploads` (or `<DOCUFLOW_DATA_DIR>\uploads`) so failed processing can be retried and previews remain available on demand. Files are named with generated document IDs, are limited to 20 MB each, and are not automatically deleted; manage this local folder under your organization's retention policy. Historical metadata and corrections remain available in SQLite.

SQLite data is **not encrypted by this application**. Protect the Windows account and device, restrict access to the database/uploads/backups, and keep confidential purchase orders out of OneDrive-synchronized folders unless approved. Documents and credentials remain local by default. When the optional Gemini emergency backup is enabled and separately authorized by the organization and for the individual document, only filtered purchase-order text may be sent to Google after local extraction fails or leaves required fields missing. API keys, passwords, signatures, company seals, comments, database records and unrelated documents are not sent. Production deployment still requires organization-approved transport/reverse-proxy configuration, database encryption/backup policy, monitoring, password recovery policy, and operational hardening.

Create a consistent local backup with the existing virtual environment:

```powershell
.\.venv\Scripts\python.exe -c "from modules.database import backup_database; backup_database(r'C:\Backups\docuflow-backup.db')"
```

To restore, stop FastAPI, Streamlit, and all other database-writing processes, then run:

```powershell
.\.venv\Scripts\python.exe -c "from modules.database import restore_database; restore_database(r'C:\Backups\docuflow-backup.db')"
```

Restoring an existing database first creates a `.pre-restore-*.bak` copy beside the live database. Keep backups on an organization-approved local or encrypted destination; they contain purchase order data.

## Local AI and resource use

The sidebar checks the actual Ollama service and configured model when needed. Incomplete/ambiguous documents use non-streaming structured requests, temperature 0, a 2048-token context and a 640-token output ceiling, with one request at a time. The request explicitly releases the model after each inference (`keep_alive=0`) due to this laptop's previous CPU memory-allocation failure; this favors memory headroom over possible warm-start speed. The JSON schema is cached in-process, and the benchmark stores Ollama-reported load, prompt-evaluation, token-generation, request, and token-count metrics for future runs. If Ollama reports that the prompt leaves insufficient context for a complete response, the app rejects it rather than silently shortening the purchase order. Memory and timeout failures show a retry message; the uploaded file stays available and any locally parsed fields are retained for review. Set `LOCAL_AI_TIMEOUT_SECONDS` to a positive number of seconds to change the default 30-second local inference timeout. Scanned/image-only PDFs are detected; OCR is not available.

## Optional Gemini emergency backup

Local deterministic extraction and Qwen2.5:1.5B remain the primary providers. Gemini is a disabled-by-default emergency backup; it is never a primary or cloud-only mode and is not called when deterministic or local extraction succeeds with the required fields. The backend may use the approved free-tier model only after Ollama is unavailable, reports insufficient memory, times out, returns invalid structured data, or leaves required fields missing. A quota error stops the request; there are no retries or paid-provider switches.

Configure these variables only in the backend environment (see the sanitized root `.env.example`):

```text
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.5-flash-lite
GEMINI_BACKUP_ENABLED=false
LOCAL_AI_TIMEOUT_SECONDS=30
```

For local setup, enter the key in the blank `GEMINI_API_KEY=` line in `%LOCALAPPDATA%\DocuFlowAI\.env`. This file is outside the repository and is loaded by the backend at startup; it is separate from the sanitized `.env.example`. Paste the key directly after `=` without adding it to a terminal command, frontend variable, chat, source file, screenshot or support message. A non-empty Windows/process environment variable takes precedence over `.env`. Restart the API with `start_api.bat` or `start_react.bat` after changing settings.

The API key is never sent to or returned to the frontend; the status API exposes only whether a key is configured. The configured model is restricted to `gemini-3.5-flash-lite`; use a Google account/project with free-tier access and verify its current terms and quota before enabling it. Google may use free-tier submissions to improve its products. To enable the emergency backup, change `GEMINI_BACKUP_ENABLED=false` to `GEMINI_BACKUP_ENABLED=true` in the `%LOCALAPPDATA%\DocuFlowAI\.env` and restart the API. Then sign in as Super Admin, open **System Health → Emergency AI backup**, and use **Test backup connection**; that sends fictional test data only. Backend enablement alone is insufficient: an Organization Admin must permit external processing for the organization, and the uploading employee must separately authorize the specific document. Both permissions default to off and are checked again when processing starts. Benchmarks cannot use Gemini. If any permission, configuration, or request is unavailable, local extracted fields are preserved for manual completion.

Only filtered PDF purchase-order text is sent; lines naming passwords, keys, tokens, signatures, seals or bank details are removed, recognized secret values are redacted, and detected prompt-injection instructions stop the external request. The user comment, database, account data and other documents are not sent. Existing local values take precedence over Gemini conflicts, which are flagged for human review. Processing metadata records the provider, fallback reason, duration and validation summary.

Admin Copilot remains deterministic and database-backed by default. Its optional Gemini assistance is limited to general DocuFlow page guidance and receives only allowlisted business-topic tags, never the question or database results. It remains Super Admin-only; unrelated and prompt-injection questions are rejected by the backend.

The PDF reader caches extracted text and page metadata across Streamlit reruns, but rasterizes a preview only after the employee opens it. Text is discarded from review session state after successful extraction; source PDFs are not persisted. Processing reports measured PDF-read, deterministic-parse, AI (when used), financial-validation, and total elapsed times. A processing marker is removed in `finally`; an orphaned marker older than the configured request deadline is cleared with a retry message.

## DocuFlow Copilot

DocuFlow Copilot is a read-only floating assistant visible only to authenticated Super Admin accounts. It is mounted inside the existing React admin shell and keeps its conversation while navigating between admin pages; logout clears it.

`POST /api/v1/admin/copilot/chat` and `GET /api/v1/admin/copilot/status` require a Super Admin role on every request and use the existing cookie-session and CSRF conventions. The backend rejects unrelated topics, prompt-injection attempts, credential requests and mutation commands before database access. Questions are classified by a lightweight allowlisted Python intent router, then answered from existing organizations, users, documents, authorization, benchmark and system status services. Database lookups use parameterized queries and never accept AI-generated SQL.

Common counts and reports are deterministic. Ollama is not required for Copilot responses and no complete database dump or credential data is sent to a model. Supported questions include organization and employee counts, document progress and failures, comments, authorization/seal status, approval history, organization comparisons, benchmark time savings, approved values by currency and system health. The assistant provides existing-page navigation links but never performs account or document mutations.

## Fictional samples and local benchmark

`sample_data/` contains five fictional PDFs and expected extraction JSON. Regenerate the PDFs with:

```powershell
.\.venv\Scripts\python.exe sample_data\generate_samples.py
```

Run actual, sequential Ollama extraction on those samples with:

```powershell
.\.venv\Scripts\python.exe -m benchmarks.run_sample_extractions
```

The runner records actual model outputs and processing durations in `benchmarks/ollama_sample_results.json`. These synthetic examples are functional checks, not a representative accuracy measurement or time-savings claim.

The **Business Reports** page also provides weekly productivity reporting for Organization Admin and Super Admin, alongside a paired manual-versus-AI benchmark using only these exact bundled PDFs:

- The weekly report offers current/previous Monday–Sunday weeks and custom dates, grouped in IST. Super Admin can filter by organization; Organization Admin data is scoped by the backend to their organization.
- Measured hours saved use unique confirmed, completed comparable pairs: `SUM(manual seconds - AI-assisted end-to-end seconds) / 3600`. AI-assisted end-to-end time includes PDF reading, extraction, human review/corrections, approval and Excel generation; inference duration alone is not treated as an end-to-end result.
- Estimated operational savings are displayed separately and use the measured average saved seconds multiplied by current export-eligible approved documents. Pending, rejected and ineligible documents are not counted. Negative savings remain visible; without valid comparable benchmark pairs the report says **Insufficient measured data**.
- The report includes processed/approved/pending counts, measured manual and AI-assisted duration, measured savings, estimated savings, measured time reduction, daily measured savings and a 12-week trend. See [docs/CHANGE_REQUEST.md](docs/CHANGE_REQUEST.md) and [docs/MAINTENANCE.md](docs/MAINTENANCE.md) for formulas, controls, assumptions and owner questions.

- The manual baseline includes a blank Excel template and an app timer. It must be completed without AI and explicitly confirmed by the tester. The timer measures elapsed wall-clock time, including time away.
- An externally completed manual task can be entered as user-reported time with its time basis. The app does not create manual timing values automatically.
- AI benchmark records are stored in the separate `benchmark_runs` table; they do not count as ordinary processed documents. Only completed manual/AI pairs for the same sample contribute to time-saved results.
- The AI-assisted run includes upload through review, approval, and Excel generation. Review is elapsed time, not active employee time. The raw local AI request duration is shown separately.
- The benchmark report workbook has **Benchmark Runs**, **Paired Results**, and **Methodology** sheets. The approved benchmark workbook remains subject to financial validation and reviewer confirmation.
- Raw extraction accuracy is compared with the fictional expected JSON and shown separately from the approved, post-review result. It is not a production accuracy claim.
- Editable workload and hourly-cost inputs are scenario assumptions, default to zero, and do not appear until there is at least one completed pair. Negative time savings remain negative.

See [docs/BENCHMARK_METHODOLOGY.md](docs/BENCHMARK_METHODOLOGY.md) before collecting measurements.

## Metrics and limitations

Dashboard operational counts and charts use saved local document records. Measured benchmark results and time-savings scenarios are shown separately in Business Analytics and use only completed paired benchmark measurements. The existing PO 01 benchmark pair records a **229.497-second** manual run and an **82.059-second** approved AI-assisted end-to-end run. Its measured time difference is **147.438 seconds (64.24%)**; raw accuracy is **50/50 fields across two extraction attempts**, and final approved accuracy is **25/25 fields across one approved run**. One additional extraction attempt failed and one remains incomplete; neither contributes to the final approved accuracy denominator. These are sample-specific measurements, not a production accuracy or time-savings claim. The earlier five-PDF local extraction run averaged **18.64 seconds**, with all five synthetic expected outputs matched; this historical result is not a new post-change model benchmark. Automated AI tests use mocks except where explicitly stated and do not count as live model measurements.

At the latest processing investigation, Windows reported **5.86 GiB** visible physical memory and **0.66 GiB** free; Ollama had the 986 MB Qwen model installed but no model loaded and no active inference. Because of the previous CPU allocation failure and limited current headroom, no new live inference, model-size comparison, or cold/warm comparison was attempted. The supplied 27.1 KB `Demo_Purchase_Order.pdf` was processed in an isolated test using the deterministic path: PDF read **0.012 s**, field parse **0.020 s**, validation **0.009 s**, combined processing **0.042 s**; financial validation passed and an approved workbook was generated. These timings do not include interactive user review. See [docs/AI_LOG.md](docs/AI_LOG.md) for diagnostic evidence, parser coverage, browser checks, tests, and remaining limitations.

The app does not verify whether an employee opened or saved a downloaded workbook. Correction duration is not measured as a separate active-work interval. App timers include elapsed waiting time. Automatic backups, database encryption, OCR, and password recovery are not implemented. Authentication and tenant isolation are enforced by the FastAPI application; the local SQLite database itself is not encrypted.

The Day-2 approval and reporting work was implemented and tested with assistance from Copilot SDK in VS Code. See [docs/AI_LOG.md](docs/AI_LOG.md) for actual test results, production-record fingerprint checks, remaining limitations, and browser-verification status.

## Project structure

- `app.py` — Streamlit entry point and navigation.
- `modules/` — Ollama extraction, PDF reading, validation, SQLite lifecycle, and approved Excel export.
- `backend/` — FastAPI auth/session services, administrator APIs, versioned routes, request schemas, and single-worker processing orchestration.
- `views/` — Overview, upload/review/export, persistent history, reports, benchmark workflow, and help.
- `assets/style.css` — Local interface styling.
- `sample_data/` — Fictional PDFs and expected extraction JSON.
- `benchmarks/` — Local Ollama test runner and actual result record.
- `docs/` — Assignment, AI usage, benchmark method, proposed adoption plan, and maintenance records.
- `tests/` — Unit, storage, export, and Streamlit workflow tests. Tests use temporary database directories.
- `start_api.bat` — Starts Uvicorn bound to `127.0.0.1:8000`; `start.bat` blocks the unauthenticated Streamlit fallback by default.
- `start_react.bat` — Starts or reuses the local FastAPI and React/Vite services without launching Streamlit.
- `frontend/` — React workspace, live API client, responsive pages, styles and Vite development proxy.

An integrity-checked pre-authentication SQLite backup is retained at `%LOCALAPPDATA%\DocuFlowAI\backups\docuflow-pre-auth-20261209-201130.db`. Existing documents and benchmark measurements are assigned to the protected `legacy-org`; newly created client organizations do not inherit them. API integration and isolation tests use fictional accounts and temporary databases.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

See [docs/MAINTENANCE.md](docs/MAINTENANCE.md) for backup and restoration guidance and [docs/AI_LOG.md](docs/AI_LOG.md) for verified model and test observations.


## Assignment documentation

| Document | Purpose |
|---|---|
| [Problem and Solution](docs/PROBLEM_AND_SOLUTION.md) | Business problem and proposed solution |
| [Change Request](docs/CHANGE_REQUEST.md) | Day-2 customer requirements and implementation |
| [Business Research](docs/BUSINESS_RESEARCH.md) | Ten potential Bengaluru business prospects |
| [Customer Outreach](docs/CUSTOMER_OUTREACH.md) | WhatsApp, email and 60-second demonstration drafts |
| [Customer Feedback](docs/CUSTOMER_FEEDBACK.md) | Proposed complaint response and usability improvements |
| [Adoption Plan](docs/ADOPTION_PLAN.md) | Proposed employee onboarding and pilot strategy |
| [Benchmark Methodology](docs/BENCHMARK_METHODOLOGY.md) | Measurement approach and limitations |
| [AI Usage Log](docs/AI_LOG.md) | AI tools, prompts, mistakes and engineering contributions |
| [Maintenance](docs/MAINTENANCE.md) | Troubleshooting, recovery and maintenance |

## Testing status

The latest recorded backend recovery regression suite passed 193 Python tests.

Frontend TypeScript checking and production build passed. ESLint reported zero errors and two existing warnings.

These are previously recorded results. A fresh regression run of the final submission version remains necessary.

## Future improvements

- OCR support for scanned purchase orders.
- Invoice and email document processing.
- Improved extraction across unfamiliar document layouts.
- Database encryption and automated backup policies.
- Production deployment and security hardening.
- Employee usability testing.
- Larger end-to-end benchmark studies.

## Author

**Vikas Kumar**

B.Tech — Artificial Intelligence and Machine Learning  
REVA University, Bengaluru

Developed for the NiyamKavach AI Labs internship assignment.

This project demonstrates AI-assisted software engineering, document automation, human-controlled AI adoption and measurable business productivity.

All business documents and operational demonstrations use fictional data. No prospective businesses were contacted.