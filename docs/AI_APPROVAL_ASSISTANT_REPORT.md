# Manager Approval Assistant Report

## Implementation

Added a Manager-only, revision-bound analysis workflow. Deterministic parsing of the source PDF, current review values, and validation results remain authoritative. The assistant checks labeled source evidence, line-item evidence, financial mismatches, unsupported-document markers, organization-scoped duplicates, and current revision status. Results are cached only for the same organization, document, and revision; simultaneous analysis is bounded. The API records analysis separately from later human decisions.

When required source data is incomplete, optional Qwen extraction is attempted only above the existing memory threshold. Candidates remain explicitly unverified and cannot replace source values or change validation. Gemini remains subject to existing backend, organization, and document permission checks. Provider failure and low memory leave deterministic analysis available. Complete deterministic input does not invoke an AI provider.

The review panel presents findings, evidence excerpts, affected fields, recommendation notes, history, and contextual links/actions. Applying a suggested note does not submit a decision. Review, correction, rejection, approval, authorization, signature/seal, revision, organization-access, and export controls remain separate and enforced by existing backend workflows.

## Examples

- For an empty `Supplier:` followed by a delivery address, the assistant reports that supplier evidence is missing, treats the address separately, and does not recommend approval. The employee must verify the supplier from the source or provide a corrected document.
- For a reviewed grand total that differs from the labeled source amount, it reports both values as a mismatch and leaves the reviewed value unchanged.
- For an invoice without purchase-order markers, it marks the document as unsupported for purchase-order approval. It does not invent a Manager rejection reason.

## Files changed for this feature

- `backend/services/approval_assistant.py`
- `backend/schemas/approval_assistant.py`
- `backend/routers/documents.py`
- `modules/pdf_reader.py`
- `modules/database.py`
- `frontend/src/components/common/ManagerApprovalAssistant.tsx`
- `frontend/src/pages/DocumentReviewPage.tsx`
- `frontend/src/api/client.ts`
- `frontend/src/types/api.ts`
- `frontend/src/index.css`
- `tests/test_approval_assistant.py`
- `tests/test_manager_document_workflow.py`
- `README.md`
- `docs/AI_LOG.md`
- `docs/MAINTENANCE.md`
- `docs/AI_APPROVAL_ASSISTANT_REPORT.md`

The repository already contained unrelated worktree changes; this list is scoped to the approval-assistant work.

## Verification

- Focused service and authenticated workflow tests: **11 passed**.
- Complete Python test suite: **190 passed**, with one upstream Starlette/httpx deprecation warning.
- Frontend typecheck: passed.
- ESLint: **0 errors**, 2 existing Fast Refresh warnings in `ThemeProvider.tsx` and `toast.tsx`.
- Frontend production build: passed.
- Browser history: in the initial verification run, the existing DocuFlow tab was blank before and after reload, so interactive verification was not completed at that time.
- Later authenticated browser check: after the user signed in with the existing Manager account, opening fictional PO `VRL-PO-2026-204` and clicking **Review with AI** displayed an **Unable To Verify** recommendation, source-verification findings, and the employee comment as contextual information. The exact authenticated HTTP status/body was not captured. No document field, approval, rejection, or other business decision was changed.

## Limitations

The assistant is advisory and does not replace a Manager's source review. It does not perform OCR on scanned PDFs. The later browser check confirms that the control and a result rendered in the authenticated Manager session; it does not establish that the recommendation was correct, capture the exact HTTP response, or verify navigation across pages or a five-minute connection monitor.
