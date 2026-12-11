# DocuFlow AI Excel Quality Report

## Confirmed extraction and approval root cause

In the fictional `VRL_PO_Missing_Supplier.pdf`, the `Supplier:` value is empty and `Delivery Address:` contains `Bengaluru, Karnataka, India`. PDF text extraction returned labels and values on separate lines. The deterministic parser skipped the empty line and read the next non-section text as the supplier, including the delivery-address label and value. Validation treated any non-empty supplier string as valid, and approval trusted the persisted validation summary instead of validating the current reviewed fields.

The parser now stops at labeled field boundaries and retains the supplier as missing. AI extraction post-processing rejects a supplier that matches the delivery address. Semantic validation blocks delivery-address text in the supplier field, avoids inferring item numbers from descriptions, and does not invent units. The previously approved fictional record was inspected read-only and found approved and authorized despite the missing supplier in its source. It should be reviewed and invalidated through the normal audited, organization-scoped workflow, then corrected and resubmitted. No production record was changed.

## Changes completed

- Approval and export revalidate the current revision's reviewed values before allowing a business record to be approved or exported. Existing tenant, role, human-review, revision, authorization, signature and seal checks remain enforced.
- The purchase-order summary, order data, product analysis and validation/audit sheets use the shared enterprise workbook builder and existing styling helpers.
- Order details and line items are structured in Excel tables. Dates and monetary values use typed cells and appropriate formats; identifiers remain text. Data tables are filterable, panes are frozen, widths are set, and user-controlled text is explicitly written as literal text.
- Product quantities are summarized by unit instead of adding incompatible units. The analysis retains totals and value distribution with readable product categories and a chart.
- Validation and audit display readable event names, current status, checks, blocking issues/warnings, original and reviewed values, correction history, human reviewer and approver details, authorization, processing method/timings and revision information.
- A4 print settings, professional worksheet styling, hidden gridlines, logo/signature/seal images and signature sizing are applied where available.
- Benchmark reports retain their supplied metrics and meanings; blank templates and benchmark reports are explicitly labeled as non-approved business records.
- Four database tests were corrected to use internally consistent fictional values; the “human review required” error is preserved before current-field validation is reported.

## Files changed for this work

- `.gitignore`
- `modules/ai_engine.py`
- `modules/database.py`
- `modules/excel_export.py`
- `modules/local_parser.py`
- `modules/validator.py`
- `views/benchmark.py`
- `tests/test_ai_engine.py`
- `tests/test_api.py`
- `tests/test_benchmark.py`
- `tests/test_database.py`
- `tests/test_excel_export.py`
- `tests/test_local_parser.py`
- `tests/test_review_validation.py`
- `docs/AI_LOG.md`
- `docs/MAINTENANCE.md`
- `docs/EXCEL_QUALITY_REPORT.md`

## Fictional sample workbooks

- [Approved purchase-order sample](../sample_data/exports/fictional-approved-po.xlsx)
- [Benchmark report sample](../sample_data/exports/fictional-benchmark-report.xlsx)
- [Blank purchase-order template](../sample_data/exports/blank-purchase-order-template.xlsx)

All sample business names, people, IDs and data are fictional. OpenPyXL reopened all three workbooks. Verification confirmed four sheets in each, A4 page setup and hidden gridlines; the approved PO also has the expected order tables, product chart, typed dates/text and three 240×72 logo/signature/seal images. The benchmark has its metrics table and product chart. Formula-injection behavior is covered by the workbook regression test.

## Test results

- Focused command: `.\.venv\Scripts\python.exe -m pytest -q tests/test_excel_export.py tests/test_upload_flow.py tests/test_benchmark.py` — **31 passed**.
- Complete command: `.\.venv\Scripts\python.exe -m pytest -q` — **177 passed**, with one upstream Starlette/httpx deprecation warning.
- Frontend typecheck: **passed**.
- Frontend lint: **passed with 0 errors** and two existing Fast Refresh warnings in `ThemeProvider.tsx` and `toast.tsx`.
- Frontend production build: **passed**.
- Browser verification: inspected the shared page at `/documents/fictional-doc-001`. Review content rendered, but its service indicator showed **Reconnecting** and the browser recorded repeated HTTP 404 resource failures. The frontend root and public API health check returned HTTP 200; the protected system-status route returned HTTP 401 when checked without the browser session. The browser tool did not expose the failing request URL, so its cause remains undetermined. No restart or data change was made. Workbook rendering was checked with OpenPyXL rather than a spreadsheet GUI.

## Remaining limitations and recommended action

- The affected historical approval/authorization remains unchanged. Have an authorized organization user review it and use the audited revocation/review workflow before relying on or re-exporting that purchase order; do not silently rewrite the record.
- Scanned/image-only documents still require a human-readable source because OCR is not implemented.
- Excel output cannot be recalled once downloaded, and the application cannot verify whether a downloaded workbook was subsequently modified.
- The shared browser page's repeated 404 and reconnecting indicator remain unresolved; the app content rendered and the backend health endpoint was available, but the failing request could not be identified.
- A visual spreadsheet-application walkthrough was not performed. OpenPyXL verifies workbook structure and styles, not every renderer's print pagination or image placement.
