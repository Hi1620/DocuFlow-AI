# Problem and Solution

## Assignment and fictional business

This project addresses NiyamKavach AI Labs' **Problem D: AI adoption in a company**. The scenario is a fictional Bengaluru export company with 50 employees. Its operations team receives supplier purchase orders as PDFs and manually copies buyer, supplier, purchase-order, date, currency, total, and line-item details into Excel.

## Users and current pain

- **Officers / operations employees** handle incoming purchase orders and spreadsheet entry.
- **Managers** verify source documents, resolve exceptions, and approve records.
- **Organization Admins** manage employee access and monitor organization-level workflow.
- **Owners / Super Admins** need a transparent view of workload and measured productivity.

Manual transcription is repetitive and can cause missed fields, inconsistent formats, arithmetic discrepancies, duplicate records, and delays. AI creates its own risks: plausible but incorrect supplier or financial values, privacy exposure, low-memory failures, and misplaced confidence. The owner therefore needs a supervised workflow rather than automatic posting.

## Solution and scope

DocuFlow AI provides **Upload → Process → Review and save → Validate → Awaiting Approval → Approve/Reject → Excel export**. The default React/FastAPI application parses PDFs locally, uses the configured local Qwen model only when deterministic extraction is incomplete, and keeps suggestions as draft data. Employees compare and correct fields against the source. Managers authorize the current revision; the backend blocks export unless the required human approval, revision, validation, role, organization scope, and authorization checks pass. The resulting workbook uses **PO Summary**, **Purchase Order Data**, **Product Analysis**, and **Validation and Audit** sheets.

The optional Gemini emergency backup is disabled by default and requires backend, organization, and document-level permission. Local storage is not encrypted by this application. The PDF is retained by the FastAPI workflow for retry and preview; access, retention, backup destination, and device protections must be approved by the organization.

Current product scope includes text-based PDF extraction, local AI suggestions, editable human review, deterministic validation, revision and activity history, role- and organization-scoped approval, gated Excel export, and weekly productivity reports. The separate benchmark workflow accepts only the bundled fictional samples.

Out of scope or unavailable: OCR for image-only PDFs, encrypted database storage, automatic backup scheduling, enterprise identity integration, password recovery, automatic supplier/payment actions, and validated company-wide accuracy or savings. The application cannot confirm that a downloaded workbook was opened or used. Timed review is elapsed wall-clock time, not active employee time.

## Measured evidence and estimates

One completed paired benchmark for fictional `po_01_standard.pdf` recorded a manual elapsed duration of **229.497 seconds** and AI-assisted end-to-end duration of **82.059 seconds**, a sample difference of **147.438 seconds (64.24%)**. The AI-assisted measure includes review, approval, and workbook generation. This is one synthetic task, not a representative business result.

A separate historical local-model run averaged **18.64 seconds** of AI request time over five fictional PDFs, with all five matching coding-agent-authored expected outputs. These checks are synthetic and do not establish production accuracy. Weekly measured savings use confirmed comparable benchmark pairs. Operational weekly figures are explicitly estimates based on the measured average and eligible approved-document counts; no live-company hours saved are established.

## Proposed success criteria

These are pilot targets for owner approval, not results already achieved:

1. **Control:** zero successful exports of pending, rejected, stale, unauthorized, or validation-blocked revisions; retain regression tests for each denial.
2. **Quality:** on an initial proposed set of 20 comparable pilot orders (10 per employee), target at least 98% of required fields correct after human review against the source; record raw suggestions and corrections separately. Owner approval is required before using this threshold.
3. **Time:** on those same tasks and one consistent time basis, target at least a 15% reduction in median end-to-end handling time. Report negative results and sample size.
4. **Usability:** after short training, each employee completes three consecutive upload/review/submission tasks without facilitator help and without an unresolved critical usability issue.
5. **Adoption and privacy:** no customer documents until storage/access/retention are approved; do not expand beyond the pilot until employees and the owner review results.

No employee pilot, customer interviews, or company-wide measurement has been conducted. See [ADOPTION_PLAN.md](ADOPTION_PLAN.md) for the proposed two-employee pilot and measurement protocol.

## Benchmark method

The benchmark uses only the exact fictional PDFs in `sample_data/`; the blank template has the same four-sheet enterprise structure as the approved workbook and contains no extracted or expected data. It pairs only completed, comparable measurements for the same sample. Time saved is manual duration minus AI-assisted end-to-end duration, and negative values are retained. App timing is elapsed wall-clock time; external timing retains its declared basis. Workload and hourly-cost projections are editable assumptions, not measured business outcomes.

See [BENCHMARK_METHODOLOGY.md](BENCHMARK_METHODOLOGY.md) for formulas, validation, timing caveats, and safe collection instructions.
