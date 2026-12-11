# Maintenance

## Local setup

The supported default is the authenticated React workspace with FastAPI. For a fresh Windows machine, install Python 3.12, Node.js 20.19+ or 22.12+, and Ollama; create the virtual environment and install dependencies as described in [README.md](../README.md#fresh-windows-setup). Existing installations should reuse `.venv` and `frontend/node_modules`; do not recreate environments or reinstall dependencies without need.

```powershell
.\.venv\Scripts\python.exe -m backend.cli.create_admin
```

Run that command only when no platform administrator exists. Password entry is prompted and not echoed. Then launch the API and frontend together:

```powershell
.\start_react.bat
```

Open `http://127.0.0.1:5173`; FastAPI binds to `127.0.0.1:8000`. Ollama and `qwen2.5:1.5b` are needed only for local-model suggestions. The unauthenticated Streamlit fallback is disabled by default and is not the normal application.

The API and Streamlit initialize/migrate the local database at startup. Migrations are additive; existing document rows are preserved. Legacy `Deferred` statuses migrate to `Needs Review`, with a migration activity recorded.

## FastAPI startup and connection diagnostics

`start_react.bat` reuses a healthy API on port 8000 and Vite on port 5173. `start_api.bat` can be used to start only the API. Both scripts validate the DocuFlow API contract and refuse incompatible port conflicts without stopping processes. Do not terminate an unknown listener automatically.

The React launcher starts the API with the project `.venv` when port 8000 is stopped, then waits for health and required routes before starting/reusing Vite and opening the browser. A separate local supervisor checks the backend every five seconds and applies a 20-second cooldown, with at most three recovery attempts in 15 minutes. It reuses a compatible API and does not restart the backend in response to opening or refreshing a browser tab. Before replacing an outdated DocuFlow process, it verifies the listener's process identity and asks the API to drain requests and confirm no active processing or SQLite writer; if the API cannot confirm it is safe, or the listener is not this project, recovery stops without terminating a process. Old or unresponsive backends that do not implement this safety check may require manual intervention.

New API starts write Uvicorn and application errors to `%LOCALAPPDATA%\DocuFlowAI\logs\api.log` (with one rotated `.1` log). The `/api/v1/health` route is a public, read-only process/database check with a short SQLite timeout; it does not query AI providers and backs the frontend connection indicator. `/api/v1/system/status` is authenticated and reports Ollama and memory separately, so HTTP 401 indicates an authentication/session issue and AI failure should not mark FastAPI disconnected. Temporary read failures are retried with bounded backoff; uploads, approvals and other writes are not automatically retried.

SQLite may wait up to 15 seconds for a lock. The React API client allows 20 seconds for ordinary requests and 30 seconds for uploads. On low-memory machines, keep AI work serialized and leave Ollama unloaded when it is not needed; non-AI review functions remain available if local inference is unavailable.

See the [backend stability investigation report](BACKEND_STABILITY_REPORT.md) for the latest evidence, validation results, and remaining limitations.

## Local AI

Deterministic PDF text extraction runs first. If required fields remain missing or ambiguous, the local Ollama model `qwen2.5:1.5b` is the primary AI provider. The optional Gemini emergency backup is disabled by default and requires backend configuration, organization permission, and document-specific permission; it is never used when local extraction succeeds. Only filtered, minimum-necessary purchase-order text can be submitted. Passwords, keys, signatures, seals, database records and unrelated documents are excluded. Benchmarks must not call Gemini. See the [Gemini configuration guidance in README](../README.md#optional-gemini-emergency-backup). Scanned/image-only documents are detected, but OCR is not implemented.

The React review and upload pages include a deterministic `AI Document Analysis` panel. It explains authoritative processing errors, validation findings, extracted values, duplicate signals, scanned-PDF status and recorded Manager rejection reasons. The panel does not call Qwen, Gemini or another external service. It never fills or changes values; employees must compare with the source, make any corrections themselves, confirm the review and save to revalidate. Passing validation only returns the record to the normal approval workflow; authorization and approval remain separate human actions. The panel is hidden when a document has no issue requiring attention.

The Manager review page also offers a revision-bound Approval Assistant on demand. It uses the existing label-driven parser, current validation, and organization-scoped duplicate records; source values count as verified only when the parser identifies them in labeled source text. An empty supplier label followed by a delivery address remains unverified. If deterministic parsing is incomplete and available memory meets the existing threshold, the assistant may use the existing Qwen extraction workflow; model suggestions are shown as unverified and cannot override source evidence or blocking validation. Gemini is reachable only through the existing fallback and only when backend, organization, and document-level permission are all enabled. With low memory or provider failure, deterministic findings remain available. No value is altered and no approval/rejection action is taken automatically. Analysis and subsequent human decisions are recorded as separate document events. Managers can copy or apply the suggested note into the existing correction/rejection form, but must explicitly submit the decision. A changed revision requires a new analysis.

## Database location and data handling

By default the database is stored outside synchronized folders at:

```text
%LOCALAPPDATA%\DocuFlowAI\data\docuflow.db
```

Set `DOCUFLOW_DATA_DIR` to use another local directory. FastAPI retains uploaded PDFs under `<DOCUFLOW_DATA_DIR>\uploads` for retry and on-demand preview; Streamlit uses its in-memory upload flow. Extracted fields, reviewed revisions, line items, corrections, review/approval decisions, authorization evidence and activity history are written to SQLite. The database and uploaded PDFs are **not encrypted by the application** and should be protected with appropriate Windows account permissions and device controls. Do not use confidential documents from an unapproved OneDrive-synchronized location.

## Backup and restore

Create a transactionally consistent backup while the app is running or stopped:

```powershell
.\.venv\Scripts\python.exe -c "from modules.database import backup_database; backup_database(r'C:\Backups\docuflow-backup.db')"
```

Keep the destination on an approved, access-controlled local drive. Backups contain purchase-order information; do not email or place them in an unapproved synchronized folder.

To restore a backup:

1. Stop all DocuFlow API and Streamlit processes that could write to the database.
2. Verify that the backup is from a trusted source and has not been modified.
3. Run:

```powershell
.\.venv\Scripts\python.exe -c "from modules.database import restore_database; restore_database(r'C:\Backups\docuflow-backup.db')"
```

If a live database already exists, restore first writes a `.pre-restore-*.bak` copy beside it. The restore routine validates SQLite integrity, restores through a temporary file, and runs the normal schema initializer. Keep the pre-restore copy until the restored app has been checked.

## Revisions, duplicates, and export

- An exact SHA-256 match opens the existing document rather than creating another record.
- A matching normalized buyer and PO number requires an explicit revised-document choice; prior records are not overwritten.
- Extracted values are draft data until an authenticated reviewer saves the review. A saved review records the reviewer identity and moves a clear document to `Awaiting Approval`; blocking issues remain `Correction Required`. Any subsequent change invalidates the current review and requires it to be saved again.
- Approval is limited to authorized roles and requires the current saved review, current revision, passing blocking validation, approver identity, password verification, and explicit consent to apply the selected signature and/or company seal. Prior approvals, authorizations, revisions and activity remain in history.
- Excel export reads only the current approved revision with a current matching authorization and zero blocking validation errors. The same central check protects API, Streamlit and history downloads; no bypass flag or bulk-document export path is available. Workbook generation is logged separately from approval. A generated workbook cannot be recalled, and the app cannot verify whether it was saved.
- Approved purchase orders, benchmark reports and blank templates use the same four-sheet enterprise layout but have distinct status labels. The purchase-order sheets are **PO Summary**, **Purchase Order Data**, **Product Analysis**, and **Validation and Audit**. Exported workbooks keep identifiers as text, dates and amounts as typed cells, quantities grouped by unit, and human-readable audit/correction evidence; user-controlled text is written as literal text to prevent spreadsheet formula injection. Fictional inspection samples are in `sample_data/exports/`.
- The supplier field must remain missing when a labeled `Supplier:` field is empty; a following delivery-address field is not a supplier value. Approval and export perform current semantic validation and must not rely solely on a stored validation count. See the [Excel quality report](EXCEL_QUALITY_REPORT.md), including the recommended audited review for the previously approved fictional record.
- Generated `.xlsx`, SQLite files, backups, user PDFs, secrets, and virtual environments are excluded from Git.

## Resource guidance

The app caps uploads at 20 MB, bounds text sent to the model, uses a modest context, and serializes AI requests. Avoid other memory-intensive tasks on low-memory devices. Review duration is elapsed wall-clock time, not active employee time.

The validator uses decimal arithmetic and does not fill missing source amounts. Weekly Business Reports show measured savings only from unique, confirmed, completed benchmark pairs, using `SUM(manual seconds - AI-assisted end-to-end seconds) / 3600`. The AI end-to-end measure includes human review/corrections, approval and Excel generation; inference time alone is not compared with a complete manual task.

Operational savings are separately labeled estimates: mean saved seconds from valid comparable purchase-order pairs multiplied by current export-eligible approved documents in the selected range, then divided by 3,600. Pending, rejected and otherwise ineligible records are excluded. Negative savings remain negative. If there are no valid benchmark pairs, the report shows `Insufficient measured data`; do not enter or infer measurements to make the report appear complete.

Reporting periods use Monday–Sunday in Asia/Kolkata (IST, UTC+05:30) by default. Organization Admin queries are server-scoped to their authenticated organization. Super Admin may view authorized cross-organization summaries or filter to an organization. Existing benchmark records are read, not rewritten.

## Sample extraction benchmark

All sample PDFs are fictional. Regenerate them with:

```powershell
.\.venv\Scripts\python.exe sample_data\generate_samples.py
```

Run real local extraction sequentially and record actual results with:

```powershell
.\.venv\Scripts\python.exe -m benchmarks.run_sample_extractions
```

The benchmark sends only those fictional documents to localhost Ollama and writes actual output and duration to `benchmarks/ollama_sample_results.json`.

## Before release

Run the complete test suite, frontend type check, lint and production build. Exercise the isolated approval/export regressions and report-calculation tests. Check each navigation page, verify local-model availability, inspect a generated `.xlsx` with OpenPyXL, verify backups and restore on a separate test copy, and review database access controls. Do not test by resetting or editing the production database. This prototype does not implement database encryption, automated backup scheduling, or password recovery. A browser walkthrough is a separate verification step; do not claim one unless it was actually performed.
