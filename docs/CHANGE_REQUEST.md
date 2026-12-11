# Client Change Request

## Day-2 request from NiyamKavach AI Labs

> "Nothing the AI extracts may go into the sheet until a person approves it. And show me, the owner, a weekly count of the hours it saves."

**Status:** Implemented; automated regression and build verification recorded in [AI_LOG.md](./AI_LOG.md).

## Previous implementation

The application already supported persistent review revisions, validation, approval records, signature/seal workflows, and an Excel workbook generator. It checked the current approved revision and blocking validation errors. The review/approval controls and multiple workbook entry points did not consistently require a persisted authenticated approver authorization, however, and the workbook helper exposed an optional authorization bypass. The legacy Streamlit approval path also accepted a typed name without authenticating an approver. No weekly productivity endpoint or report section existed.

## Implemented changes

### Human approval before Excel export

- Extraction and edits remain draft/current-revision values until a human review is saved and an authorized approver approves that revision.
- The authenticated review is recorded with its reviewer identity. Editing or changing validation after a saved review clears the current reviewer and returns the document to a review-required state; the former review remains in event history.
- Approval is restricted to Manager, Organization Admin, Admin, or Super Admin roles, and the database verifies an active approver account, organization/team scope, current revision, saved review, persisted validation, approver identity, selected signature/seal, explicit consent, and current authorization content hash.
- FastAPI verifies the approver's password before invoking the database approval transaction. The Streamlit workflow now authenticates reviewer and approver accounts and no longer trusts a typed name as authorization.
- Workbook creation and generation logging unconditionally require the current revision to be approved, validation-clear, and currently authorized. The optional helper-level authorization bypass was removed. API export, history download, and Streamlit download all use this central check; there is no bulk document-export endpoint.
- An approved workbook uses **PO Summary**, **Purchase Order Data**, **Product Analysis**, and **Validation and Audit**. Pending, rejected, stale, unauthorized, or validation-blocked purchase orders cannot be represented as approved exports.
- Editing an approved document invalidates its current authorization. Authorization history and previous revisions remain preserved. Rejected, unreviewed, stale, unauthorized, or validation-blocked revisions cannot be exported.

### Weekly Productivity reports

- Added the section to Organization Admin Business Reports and Super Admin Business Reports, with current/previous Monday–Sunday week selectors, a custom date range, and a Super Admin organization filter.
- Reports show processed, approved and pending counts; measured manual and AI-assisted end-to-end time; measured savings; separately labeled operational estimates; measured time reduction; daily measured savings and a 12-week measured trend.
- Dates are grouped in Asia/Kolkata (IST, UTC+05:30). Organization Admin reports are always scoped to the signed-in organization; Super Admin may view all authorized organizations or filter one.
- Measured formula: `SUM(manual seconds - AI-assisted end-to-end seconds) / 3600`, using unique confirmed completed benchmark pairs for the same fictional purchase-order sample and comparable elapsed wall-clock basis. The existing AI end-to-end timer includes PDF reading, extraction, human review/corrections, approval, and Excel generation.
- Operational estimates use the average saved seconds from valid confirmed purchase-order benchmark pairs multiplied by current export-eligible approved documents in the selected date range, divided by 3,600. They are labeled estimates, not measured per-document savings. No baseline yields `Insufficient measured data`; pending, rejected, and ineligible documents are excluded; negative savings remain negative.
- No benchmark measurements or production database records were added or recalculated.

### Backend availability and AI provider status

- The lightweight public `/api/v1/health` check is separate from authenticated `/api/v1/system/status`. FastAPI reachability is not inferred from Ollama/Gemini availability or available memory.
- The frontend connection state distinguishes service reachability from authentication/session errors and unsupported API routes; AI provider failures are reported separately.
- Read-only requests have bounded retry behavior; uploads, approvals, and other writes are not automatically retried. See [MAINTENANCE.md](./MAINTENANCE.md) and [BACKEND_STABILITY_REPORT.md](./BACKEND_STABILITY_REPORT.md) for implementation details and the limits of browser verification.

## Files changed for this request

- Approval, authorization, review invalidation, export and reporting: `modules/database.py`, `modules/excel_export.py`, `backend/routers/documents.py`, `backend/routers/auth.py`, `backend/services/productivity.py`, `views/upload.py`.
- Reporting UI and API client: `frontend/src/types/api.ts`, `frontend/src/api/client.ts`, `frontend/src/components/analytics/WeeklyProductivitySection.tsx`, `frontend/src/pages/AnalyticsPage.tsx`, `frontend/src/pages/AdminAnalyticsPages.tsx`, `frontend/src/components/layout/AppShell.tsx`.
- Regression tests: `tests/test_api.py`, `tests/test_database.py`, `tests/test_excel_export.py`, `tests/test_upload_flow.py`, `tests/test_productivity.py`.
- Maintenance, setup and assistance record: `README.md`, `docs/CHANGE_REQUEST.md`, `docs/MAINTENANCE.md`, `docs/AI_LOG.md`.

No schema migration or new database field was required. The implementation uses existing revision, review/approver identity, approval timestamp, authorization history/content-hash, audit-event, and benchmark-pair fields. Benchmark records are read only.

## Verification

Recorded verification from the completed implementation work:

- The approval/reporting regression group passed **47 tests**; Manager AI assistant focused tests passed **11 tests**.
- The latest complete Python suite passed **190 tests**, with one upstream Starlette/httpx deprecation warning.
- Frontend typecheck and production build passed. ESLint reported **0 errors and 2 Fast Refresh warnings**.
- A later authenticated Manager browser check for fictional PO `VRL-PO-2026-204` displayed the Approval Assistant's “Unable To Verify” recommendation, source-verification findings, and employee-comment context. No document field, decision, or approval was changed. The exact authenticated HTTP status was not captured.
- The current documentation-only edits have not triggered a new test run. No five-minute authenticated dashboard monitor or successful AI-provider inference is claimed.

The test fixtures use fictional purchase orders/accounts and isolated temporary databases. The AI log records the historical production-data fingerprint comparison and test chronology; no production records were modified for this documentation work.

## Owner questions

1. Should operational estimates continue to use all comparable confirmed purchase-order pairs across history, or should the baseline be limited to a recent time window?
2. Are current operational document counts and completed benchmark pairs an acceptable proxy for measuring weekly savings, given that the current product does not capture an independently timed manual baseline for each live order?
3. Should the reporting week remain Monday–Sunday in IST for every organization, or should future organizations be allowed to select a reporting timezone?
4. Should an approved document edited after authorization immediately disappear from the approved count for its original approval week, or remain in historical approval counts while its current export eligibility is removed? Current reports retain the historical approval event in the approved count and exclude ineligible documents from estimates.
