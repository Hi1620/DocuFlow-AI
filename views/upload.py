from __future__ import annotations

import hashlib
import html
import re
import time
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from fastapi import HTTPException
from pydantic import ValidationError

from backend.security import authenticate, can_access_employee_document
from modules.ai_engine import (
    ExtractionResult,
    OLLAMA_TIMEOUT_SECONDS,
    OllamaError,
    PurchaseOrder,
    extract_purchase_order,
    get_ollama_timeout_seconds,
)
from modules.database import (
    ApprovalError,
    DocumentStoreError,
    StaleRevisionError,
    approve_document,
    create_document_record,
    defer_document,
    find_business_duplicate,
    find_document_by_hash,
    get_document,
    get_organization_seal,
    get_user_signature,
    link_revised_purchase_order,
    list_documents,
    reject_document,
    save_document_review,
)
from modules.excel_export import ExportNotAllowedError, create_excel_workbook
from modules.pdf_reader import PdfDocumentInfo, read_pdf_document, render_pdf_page
from modules.review_workflow import (
    approval_matches,
    can_approve,
    create_approval,
    purchase_order_for_review,
    record_corrections,
    reset_review_data,
)
from modules.validator import ValidationIssue, ValidationResult, validate_order
from views.ui import render_section_header

UPLOAD_HASH_KEY = "purchase_order_upload_hash"
EXTRACTION_HASH_KEY = "purchase_order_extraction_hash"
EXTRACTION_RESULT_KEY = "purchase_order_extraction_result"
EXTRACTION_ERROR_KEY = "purchase_order_extraction_error"
UPLOAD_NONCE_KEY = "purchase_order_upload_nonce"
ACTIVE_DOCUMENT_ID_KEY = "review_active_document_id"
ACTIVE_DOCUMENT_NAME_KEY = "review_active_document_name"
ORIGINAL_REVIEW_KEY = "review_original_data"
REVIEW_DATA_KEY = "review_current_data"
CORRECTION_HISTORY_KEY = "review_correction_history"
APPROVAL_KEY = "review_approval"
DECISION_KEY = "review_decision"
REVISION_ID_KEY = "review_revision_id"
REVISION_NUMBER_KEY = "review_revision_number"
PERSISTED_STATUS_KEY = "review_persisted_status"
PERSISTED_KEY = "review_document_persisted"
REVIEW_MODE_KEY = "review_mode"
BUSINESS_DUPLICATE_KEY = "review_business_duplicate"
PARENT_DOCUMENT_ID_KEY = "review_parent_document_id"
RESUME_DOCUMENT_ID_KEY = "review_resume_document_id"
PENDING_RESUME_DOCUMENT_ID_KEY = "review_pending_resume_document_id"
HISTORY_SELECTED_DOCUMENT_KEY = "history_selected_document_id"
EXCEL_BYTES_KEY = "review_excel_workbook"
PDF_READ_SECONDS_KEY = "review_pdf_read_seconds"
PDF_INFO_KEY = "review_pdf_info"
PROCESSING_HASH_KEY = "review_processing_hash"
PROCESSING_METRICS_KEY = "review_processing_metrics"
PARTIAL_EXTRACTION_KEY = "review_partial_extraction"
WORKFLOW_STARTED_KEY = "review_workflow_started"
REVIEW_STARTED_KEY = "review_started_at"
PENDING_NEW_UPLOAD_KEY = "review_pending_new_upload"
PENDING_REVIEW_RESET_KEY = "review_pending_reset"
PENDING_LINE_AMOUNT_KEY = "review_pending_line_amount"

_DETAIL_FIELDS = (
    ("Purchase order number", "purchase_order_number"),
    ("Purchase order date", "purchase_order_date"),
    ("Buyer / customer", "buyer_customer_name"),
    ("Supplier", "supplier_name"),
    ("Currency", "currency"),
    ("Delivery date", "delivery_date"),
    ("Delivery address", "delivery_address"),
    ("Payment terms", "payment_terms"),
)
_FINANCIAL_FIELDS = (
    ("Subtotal", "subtotal"),
    ("Discount", "discount"),
    ("Tax", "tax"),
    ("Shipping charges", "shipping_charges"),
    ("Grand total", "grand_total"),
)
_LINE_COLUMNS = {
    "Item number": "item_number",
    "Product description": "product_description",
    "Quantity": "quantity",
    "Unit": "unit_of_measurement",
    "Unit price": "unit_price",
    "Line amount": "line_amount",
}


def _render_progress(active_step: int) -> None:
    labels = ("1  Upload", "2  Review", "3  Export")
    columns = st.columns(3)
    for index, (column, label) in enumerate(zip(columns, labels), start=1):
        state = "complete" if index < active_step else "active" if index == active_step else "upcoming"
        with column:
            st.markdown(
                f'<div class="progress-step {state}">{label}</div>',
                unsafe_allow_html=True,
            )


def _format_file_size(size_bytes: int) -> str:
    if size_bytes >= 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    return f"{size_bytes / 1024:.1f} KB"


def _toggle_pdf_preview(state_key: str) -> None:
    st.session_state[state_key] = not bool(st.session_state.get(state_key, False))


def _render_pdf_preview_card(
    content: bytes,
    document_name: str,
    info: PdfDocumentInfo,
    *,
    preview_state_key: str,
    page_state_key: str,
) -> None:
    st.markdown(
        f'<div class="file-summary"><span class="file-badge">PDF</span>'
        f'<span><b>{html.escape(document_name)}</b><small>'
        f'{_format_file_size(info.file_size_bytes)} · {info.page_count} page(s)'
        f'</small></span></div>',
        unsafe_allow_html=True,
    )
    expanded = bool(st.session_state.get(preview_state_key, False))
    st.button(
        "Hide preview" if expanded else "View preview",
        key=f"{preview_state_key}_toggle",
        on_click=_toggle_pdf_preview,
        args=(preview_state_key,),
    )
    if not expanded:
        return

    page_number = st.number_input(
        "PDF page",
        min_value=1,
        max_value=info.page_count,
        step=1,
        key=page_state_key,
    )
    st.caption(f"Page {int(page_number)} of {info.page_count}")
    try:
        page_png = render_pdf_page(content, int(page_number))
    except ValueError as exc:
        st.error(str(exc))
        return
    st.image(page_png, use_container_width=True)


def _format_money(value: object, currency: str) -> str:
    if value is None or not str(value).strip():
        return "Not provided"
    source = str(value).strip()
    try:
        amount = Decimal(source.replace(",", ""))
    except (InvalidOperation, ValueError):
        return f"{currency} {source}".strip()
    if not amount.is_finite():
        return f"{currency} {source}".strip()
    places = 0 if currency.strip().upper() in {"JPY", "KRW", "¥"} else 2
    return f"{currency} {amount:,.{places}f}".strip()


def _widget_key(document_id: str, suffix: str) -> str:
    return f"review_widget_{document_id}_{suffix}"


def _clear_current_document_state() -> None:
    document_id = st.session_state.get(ACTIVE_DOCUMENT_ID_KEY)
    if isinstance(document_id, str):
        prefix = f"review_widget_{document_id}_"
        for key in list(st.session_state.keys()):
            if key.startswith(prefix):
                st.session_state.pop(key, None)

    for key in (
        UPLOAD_HASH_KEY,
        EXTRACTION_HASH_KEY,
        EXTRACTION_RESULT_KEY,
        EXTRACTION_ERROR_KEY,
        ACTIVE_DOCUMENT_ID_KEY,
        ACTIVE_DOCUMENT_NAME_KEY,
        ORIGINAL_REVIEW_KEY,
        REVIEW_DATA_KEY,
        CORRECTION_HISTORY_KEY,
        APPROVAL_KEY,
        DECISION_KEY,
        REVISION_ID_KEY,
        REVISION_NUMBER_KEY,
        PERSISTED_STATUS_KEY,
        PERSISTED_KEY,
        REVIEW_MODE_KEY,
        BUSINESS_DUPLICATE_KEY,
        PARENT_DOCUMENT_ID_KEY,
        EXCEL_BYTES_KEY,
        PDF_READ_SECONDS_KEY,
        PDF_INFO_KEY,
        PROCESSING_HASH_KEY,
        PROCESSING_METRICS_KEY,
        PARTIAL_EXTRACTION_KEY,
        WORKFLOW_STARTED_KEY,
        REVIEW_STARTED_KEY,
        PENDING_REVIEW_RESET_KEY,
        PENDING_LINE_AMOUNT_KEY,
        "review_approval_invalidated",
    ):
        st.session_state.pop(key, None)


def _queue_new_upload() -> None:
    st.session_state[PENDING_NEW_UPLOAD_KEY] = True


def _queue_review_reset() -> None:
    st.session_state[PENDING_REVIEW_RESET_KEY] = True


def _queue_line_amount(document_id: str, line_number: int, expected_value: str) -> None:
    st.session_state[PENDING_LINE_AMOUNT_KEY] = {
        "document_id": document_id,
        "line_number": line_number,
        "expected_value": expected_value,
    }


def _session_documents() -> list[dict[str, object]]:
    records = list_documents().to_dict(orient="records")
    for record in records:
        record["buyer_customer_name"] = record.get("customer")
    return records


def _initialize_review(result: ExtractionResult) -> None:
    original = purchase_order_for_review(result.purchase_order)
    st.session_state[ORIGINAL_REVIEW_KEY] = deepcopy(original)
    st.session_state[REVIEW_DATA_KEY] = deepcopy(original)
    st.session_state[CORRECTION_HISTORY_KEY] = []
    st.session_state[APPROVAL_KEY] = None
    st.session_state[DECISION_KEY] = None
    st.session_state[REVISION_ID_KEY] = str(uuid.uuid4())
    st.session_state[REVISION_NUMBER_KEY] = 1
    st.session_state[PERSISTED_STATUS_KEY] = "Needs Review"
    st.session_state[REVIEW_MODE_KEY] = "edit"
    st.session_state.pop(EXCEL_BYTES_KEY, None)
    st.session_state[REVIEW_STARTED_KEY] = time.time()
    document_id = st.session_state.get(ACTIVE_DOCUMENT_ID_KEY)
    digest = st.session_state.get(UPLOAD_HASH_KEY)
    if isinstance(document_id, str) and isinstance(digest, str):
        duplicate = find_business_duplicate(
            str(original.get("purchase_order_number") or ""),
            str(original.get("buyer_customer_name") or ""),
            exclude_document_id=document_id,
        )
        if duplicate:
            st.session_state[BUSINESS_DUPLICATE_KEY] = duplicate
            st.session_state[PERSISTED_KEY] = False
            return
        _persist_new_document(result, original)


def _persist_new_document(
    result: ExtractionResult,
    reviewed_data: dict[str, Any],
    *,
    parent_document_id: str | None = None,
) -> None:
    document_id = st.session_state.get(ACTIVE_DOCUMENT_ID_KEY)
    revision_id = st.session_state.get(REVISION_ID_KEY)
    digest = st.session_state.get(UPLOAD_HASH_KEY)
    document_name = st.session_state.get(ACTIVE_DOCUMENT_NAME_KEY)
    if not all(isinstance(value, str) for value in (document_id, revision_id, digest, document_name)):
        raise DocumentStoreError("The uploaded document could not be identified for saving.")
    workflow_started = st.session_state.get(WORKFLOW_STARTED_KEY)
    now = time.time()
    timings = {
        "pdf_reading_duration": st.session_state.get(PDF_READ_SECONDS_KEY),
        "ai_extraction_duration": result.processing_seconds,
        "review_elapsed_duration": 0.0,
        "total_workflow_duration": (
            max(0.0, now - workflow_started)
            if isinstance(workflow_started, (int, float))
            else None
        ),
    }
    source_data = result.purchase_order.model_dump(mode="json")
    record = create_document_record(
        document_id=document_id,
        revision_id=revision_id,
        document_name=document_name,
        document_hash=digest,
        original_ai_extraction=source_data,
        reviewed_data=reviewed_data,
        validation_summary={"error_count": 0, "warning_count": 0},
        timings=timings,
        parent_document_id=parent_document_id,
    )
    st.session_state[PERSISTED_KEY] = True
    st.session_state[PERSISTED_STATUS_KEY] = record["status"]
    st.session_state[PARENT_DOCUMENT_ID_KEY] = parent_document_id


def _validation_summary(validation: ValidationResult) -> dict[str, Any]:
    return {
        "status": validation.status,
        "error_count": len(validation.errors),
        "warning_count": len(validation.warnings),
        "checks_passed": validation.checks_passed,
        "issues": [
            {
                "field_name": issue.field_name,
                "severity": issue.severity,
                "line_number": issue.line_number,
                "explanation": issue.explanation,
            }
            for issue in validation.issues
        ],
    }


def _persist_current_review(
    document_id: str,
    result: ExtractionResult,
    validation: ValidationResult,
) -> None:
    if not st.session_state.get(PERSISTED_KEY):
        return
    revision_id = st.session_state.get(REVISION_ID_KEY)
    reviewed_data = st.session_state.get(REVIEW_DATA_KEY)
    original = st.session_state.get(ORIGINAL_REVIEW_KEY)
    if (
        not isinstance(revision_id, str)
        or not isinstance(reviewed_data, dict)
        or not isinstance(original, dict)
    ):
        return
    workflow_started = st.session_state.get(WORKFLOW_STARTED_KEY)
    review_started = st.session_state.get(REVIEW_STARTED_KEY)
    now = time.time()
    timings = {
        "pdf_reading_duration": st.session_state.get(PDF_READ_SECONDS_KEY),
        "ai_extraction_duration": result.processing_seconds,
        "review_elapsed_duration": (
            max(0.0, now - review_started)
            if isinstance(review_started, (int, float))
            else None
        ),
        "total_workflow_duration": (
            max(0.0, now - workflow_started)
            if isinstance(workflow_started, (int, float))
            else None
        ),
    }
    saved = save_document_review(
        document_id=document_id,
        expected_revision_id=revision_id,
        original_ai_extraction=result.purchase_order.model_dump(mode="json"),
        reviewed_data=reviewed_data,
        validation_summary=_validation_summary(validation),
        corrections=st.session_state.get(CORRECTION_HISTORY_KEY, []),
        timings=timings,
    )
    st.session_state[REVISION_ID_KEY] = saved["revision_id"]
    st.session_state[REVISION_NUMBER_KEY] = saved["revision_number"]
    st.session_state[PERSISTED_STATUS_KEY] = saved["status"]
    if saved["revision_created"]:
        st.session_state[APPROVAL_KEY] = None
        st.session_state[REVIEW_MODE_KEY] = "edit"
        st.session_state.pop(EXCEL_BYTES_KEY, None)
        st.session_state["review_approval_invalidated"] = True


def _load_persisted_review(document_id: str, document_hash: str) -> bool:
    document = get_document(document_id)
    if (
        document is None
        or not isinstance(document.get("current_revision"), dict)
        or not isinstance(document.get("original_ai_extraction"), dict)
    ):
        return False
    revision = document["current_revision"]
    try:
        source = PurchaseOrder.model_validate(document["original_ai_extraction"])
    except ValidationError as exc:
        raise DocumentStoreError(
            "The saved extraction could not be loaded. Contact your administrator before editing this record."
        ) from exc
    result = ExtractionResult(
        purchase_order=source,
        processing_seconds=float(document.get("ai_extraction_duration") or 0.0),
        model="qwen2.5:1.5b",
    )
    reviewed_data = deepcopy(revision.get("reviewed_data") or {})
    base_data = deepcopy(revision.get("base_reviewed_data") or reviewed_data)
    st.session_state[UPLOAD_HASH_KEY] = document_hash
    st.session_state[EXTRACTION_HASH_KEY] = document_hash
    st.session_state[EXTRACTION_RESULT_KEY] = result
    st.session_state[ACTIVE_DOCUMENT_ID_KEY] = document_id
    st.session_state[ACTIVE_DOCUMENT_NAME_KEY] = document["document_name"]
    st.session_state[ORIGINAL_REVIEW_KEY] = base_data
    st.session_state[REVIEW_DATA_KEY] = reviewed_data
    st.session_state[CORRECTION_HISTORY_KEY] = [
        {
            "field_name": item["field_name"],
            "original_value": item["original_value"],
            "corrected_value": item["corrected_value"],
            "timestamp": item["corrected_at"],
            "line_number": item["line_index"],
        }
        for item in document.get("corrections", [])
        if item.get("revision_id") == revision["revision_id"]
    ]
    st.session_state[REVISION_ID_KEY] = revision["revision_id"]
    st.session_state[REVISION_NUMBER_KEY] = revision["revision_number"]
    st.session_state[PERSISTED_STATUS_KEY] = document["status"]
    st.session_state[PERSISTED_KEY] = True
    st.session_state[PARENT_DOCUMENT_ID_KEY] = document.get("parent_document_id")
    st.session_state[PDF_READ_SECONDS_KEY] = document.get("pdf_reading_duration")
    st.session_state[WORKFLOW_STARTED_KEY] = time.time()
    st.session_state[REVIEW_STARTED_KEY] = time.time()
    st.session_state[REVIEW_MODE_KEY] = (
        "complete" if document["status"] == "Approved" else "edit"
    )
    if (
        document["status"] == "Approved"
        and document.get("approved_revision_id") == revision["revision_id"]
    ):
        st.session_state[APPROVAL_KEY] = {
            "data": reviewed_data,
            "approved_at": document.get("approval_timestamp"),
        }
    else:
        st.session_state[APPROVAL_KEY] = None
    if document["status"] == "Rejected":
        st.session_state[DECISION_KEY] = {"status": "Rejected"}
    else:
        st.session_state[DECISION_KEY] = None
    return True


def _apply_pending_reset(document_id: str) -> None:
    if not st.session_state.pop(PENDING_REVIEW_RESET_KEY, False):
        return
    original = st.session_state.get(ORIGINAL_REVIEW_KEY)
    if not isinstance(original, dict):
        return
    reset_data = reset_review_data(original)
    st.session_state[REVIEW_DATA_KEY] = reset_data
    st.session_state[CORRECTION_HISTORY_KEY] = []
    approval = st.session_state.get(APPROVAL_KEY)
    if approval_matches(approval, reset_data):
        st.session_state[REVIEW_MODE_KEY] = "complete"
    else:
        st.session_state[APPROVAL_KEY] = None
        st.session_state[REVIEW_MODE_KEY] = "edit"
    st.session_state[DECISION_KEY] = None
    st.session_state[_widget_key(document_id, "confirm")] = False
    st.session_state[_widget_key(document_id, "warning_ack")] = False
    st.session_state.pop(_widget_key(document_id, "line_items"), None)
    for _, field_name in _DETAIL_FIELDS + _FINANCIAL_FIELDS:
        st.session_state.pop(_widget_key(document_id, field_name), None)
    for key in list(st.session_state.keys()):
        if key.startswith(f"review_widget_{document_id}_confirm_line_amount_") or key.startswith(
            f"review_widget_{document_id}_apply_line_amount_"
        ):
            st.session_state.pop(key, None)
    st.session_state.pop("review_approval_invalidated", None)


def _apply_pending_line_amount(document_id: str) -> None:
    pending = st.session_state.pop(PENDING_LINE_AMOUNT_KEY, None)
    if not isinstance(pending, dict) or pending.get("document_id") != document_id:
        return
    line_number = pending.get("line_number")
    expected_value = pending.get("expected_value")
    review_data = st.session_state.get(REVIEW_DATA_KEY)
    original = st.session_state.get(ORIGINAL_REVIEW_KEY)
    if (
        not isinstance(line_number, int)
        or not isinstance(expected_value, str)
        or not isinstance(review_data, dict)
        or not isinstance(original, dict)
    ):
        return
    items = review_data.get("line_items")
    if not isinstance(items, list) or not 1 <= line_number <= len(items):
        return

    previous = deepcopy(review_data)
    updated = deepcopy(review_data)
    updated["line_items"][line_number - 1]["line_amount"] = expected_value
    history = st.session_state.get(CORRECTION_HISTORY_KEY, [])
    had_approval = st.session_state.get(APPROVAL_KEY) is not None
    if st.session_state.get(PERSISTED_STATUS_KEY) in {"Approved", "Rejected"}:
        st.session_state[ORIGINAL_REVIEW_KEY] = deepcopy(previous)
        st.session_state[CORRECTION_HISTORY_KEY] = []
        history = []
        st.session_state[REVIEW_MODE_KEY] = "edit"
    st.session_state[REVIEW_DATA_KEY] = updated
    st.session_state[CORRECTION_HISTORY_KEY] = record_corrections(
        original,
        previous,
        updated,
        history if isinstance(history, list) else [],
        datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    st.session_state[APPROVAL_KEY] = None
    st.session_state[DECISION_KEY] = None
    st.session_state[_widget_key(document_id, "confirm")] = False
    st.session_state[_widget_key(document_id, "warning_ack")] = False
    st.session_state.pop(_widget_key(document_id, "line_items"), None)
    if had_approval:
        st.session_state["review_approval_invalidated"] = True


def _process_document(document_text: str, is_scanned: bool, digest: str) -> None:
    processing_state = st.session_state.get(PROCESSING_HASH_KEY)
    if (
        isinstance(processing_state, dict)
        and processing_state.get("digest") == digest
    ):
        return
    st.session_state[PROCESSING_HASH_KEY] = {
        "digest": digest,
        "started_at": time.time(),
    }
    started_at = time.perf_counter()
    with st.status("Processing purchase order...", expanded=True) as progress:
        try:
            pdf_read_seconds = st.session_state.get(PDF_READ_SECONDS_KEY)
            if not isinstance(pdf_read_seconds, (int, float)):
                pdf_read_seconds = 0.0
            progress.write(f"Reading PDF — completed in {pdf_read_seconds:.2f} seconds")
            if is_scanned:
                raise ValueError(
                    "This looks like a scanned or image-only PDF. Scanned document "
                    "support is not available yet; OCR is not active."
                )
            if not document_text.strip():
                raise ValueError(
                    "No selectable text was found. Scanned document support is not "
                    "available yet; upload a text-based PDF."
                )

            def report_stage(stage: str) -> None:
                progress.update(
                    label=(
                        f"{stage} — "
                        f"{time.perf_counter() - started_at:.1f} seconds elapsed"
                    )
                )
                progress.write(stage)

            result = extract_purchase_order(
                document_text,
                on_stage=report_stage,
            )
            report_stage("Validating financial information")
            st.session_state[EXTRACTION_RESULT_KEY] = result
            st.session_state[EXTRACTION_HASH_KEY] = digest
            st.session_state.pop(EXTRACTION_ERROR_KEY, None)
            st.session_state.pop(PARTIAL_EXTRACTION_KEY, None)
            cached_pdf_info = st.session_state.get(PDF_INFO_KEY)
            if (
                isinstance(cached_pdf_info, dict)
                and cached_pdf_info.get("digest") == digest
                and isinstance(cached_pdf_info.get("info"), PdfDocumentInfo)
            ):
                info = cached_pdf_info["info"]
                st.session_state[PDF_INFO_KEY] = {
                    "digest": digest,
                    "info": PdfDocumentInfo(
                        page_count=info.page_count,
                        first_page_text="",
                        file_size_bytes=info.file_size_bytes,
                        text="",
                        is_scanned=info.is_scanned,
                    ),
                }
            _initialize_review(result)
            validation_started_at = time.perf_counter()
            validation = _validation_for(
                str(st.session_state[ACTIVE_DOCUMENT_ID_KEY]),
                digest,
            )
            validation_seconds = time.perf_counter() - validation_started_at
            processing_seconds = (
                float(pdf_read_seconds)
                + result.processing_seconds
                + validation_seconds
            )
            st.session_state[PROCESSING_METRICS_KEY] = {
                "pdf_read_seconds": float(pdf_read_seconds),
                "deterministic_parse_seconds": result.deterministic_parse_seconds,
                "field_extraction_seconds": result.processing_seconds,
                "ai_processing_seconds": result.ai_processing_seconds,
                "validation_seconds": validation_seconds,
                "total_processing_seconds": processing_seconds,
                "validation_status": validation.status,
                "model": result.model,
            }
            report_stage("Ready for review")
            progress.update(
                state="complete",
                label=(
                    "Ready for review "
                    f"({processing_seconds:.2f} seconds measured processing)"
                ),
            )
        except (OllamaError, ValueError, DocumentStoreError) as exc:
            if isinstance(exc, OllamaError) and exc.partial_purchase_order is not None:
                st.session_state[PARTIAL_EXTRACTION_KEY] = exc.partial_purchase_order
            st.session_state[EXTRACTION_ERROR_KEY] = str(exc)
            progress.update(
                state="error",
                label=(
                    "Could not process this document "
                    f"({time.perf_counter() - started_at:.1f} seconds)"
                ),
            )
        finally:
            st.session_state.pop(PROCESSING_HASH_KEY, None)


def _capture_text_fields(document_id: str, review_data: dict[str, Any]) -> dict[str, Any]:
    updated = deepcopy(review_data)
    detail_columns = st.columns(2)
    for index, (label, field_name) in enumerate(_DETAIL_FIELDS):
        widget_key = _widget_key(document_id, field_name)
        if widget_key not in st.session_state:
            st.session_state[widget_key] = review_data.get(field_name, "") or ""
        with detail_columns[index % 2]:
            if field_name == "delivery_address":
                st.text_area(
                    label,
                    key=widget_key,
                    height=80,
                    placeholder="Not found in the document",
                )
            elif field_name == "purchase_order_date" or field_name == "delivery_date":
                st.text_input(
                    label,
                    key=widget_key,
                    placeholder="YYYY-MM-DD or the date as printed",
                    help="Ambiguous dates are flagged for you to verify.",
                )
            else:
                st.text_input(
                    label,
                    key=widget_key,
                    placeholder="Not found in the document",
                    help="Currency examples: INR, USD, EUR, GBP.",
                )
        updated[field_name] = st.session_state.get(widget_key, "")

    st.markdown("#### Product line items")
    st.caption("Edit the table directly. Use its controls to add or remove product rows.")
    line_items_key = _widget_key(document_id, "line_items")
    rows = review_data.get("line_items")
    if not isinstance(rows, list):
        rows = []
    frame = pd.DataFrame(
        [
            {column: row.get(field, "") for column, field in _LINE_COLUMNS.items()}
            for row in rows
            if isinstance(row, dict)
        ],
        columns=list(_LINE_COLUMNS),
    )
    column_config = {
        column: st.column_config.TextColumn(column)
        for column in _LINE_COLUMNS
    }
    edited = st.data_editor(
        frame,
        key=line_items_key,
        num_rows="dynamic",
        hide_index=True,
        use_container_width=True,
        column_config=column_config,
    )
    line_items: list[dict[str, str]] = []
    for row in edited.to_dict(orient="records"):
        normalized: dict[str, str] = {}
        for column, field_name in _LINE_COLUMNS.items():
            value = row.get(column)
            try:
                is_empty = value is None or bool(pd.isna(value))
            except (TypeError, ValueError):
                is_empty = value is None
            normalized[field_name] = "" if is_empty else str(value)
        line_items.append(normalized)
    updated["line_items"] = line_items

    financial_columns = st.columns(2)
    for index, (label, field_name) in enumerate(_FINANCIAL_FIELDS):
        widget_key = _widget_key(document_id, field_name)
        if widget_key not in st.session_state:
            st.session_state[widget_key] = review_data.get(field_name, "") or ""
        with financial_columns[index % 2]:
            st.text_input(
                label,
                key=widget_key,
                placeholder="Not found in the document",
            )
        updated[field_name] = st.session_state.get(widget_key, "")
    return updated


def _update_review_state(
    document_id: str,
    document_hash: str,
    updated: dict[str, Any],
) -> None:
    if st.session_state.get(UPLOAD_HASH_KEY) != document_hash:
        return
    previous = st.session_state.get(REVIEW_DATA_KEY)
    original = st.session_state.get(ORIGINAL_REVIEW_KEY)
    history = st.session_state.get(CORRECTION_HISTORY_KEY, [])
    if not isinstance(previous, dict) or not isinstance(original, dict):
        return
    if updated != previous:
        if st.session_state.get(PERSISTED_STATUS_KEY) in {"Approved", "Rejected"}:
            original = deepcopy(previous)
            history = []
            st.session_state[ORIGINAL_REVIEW_KEY] = original
            st.session_state[CORRECTION_HISTORY_KEY] = history
            st.session_state[REVIEW_MODE_KEY] = "edit"
        st.session_state[REVIEW_DATA_KEY] = updated
        st.session_state[CORRECTION_HISTORY_KEY] = record_corrections(
            original,
            previous,
            updated,
            history if isinstance(history, list) else [],
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        approval = st.session_state.get(APPROVAL_KEY)
        if approval is not None and not approval_matches(approval, updated):
            st.session_state[APPROVAL_KEY] = None
            st.session_state["review_approval_invalidated"] = True
        st.session_state[_widget_key(document_id, "confirm")] = False
        st.session_state[_widget_key(document_id, "warning_ack")] = False
        if isinstance(st.session_state.get(DECISION_KEY), dict):
            st.session_state[DECISION_KEY] = None


def _validation_for(document_id: str, document_hash: str) -> ValidationResult:
    review_data = st.session_state.get(REVIEW_DATA_KEY)
    if not isinstance(review_data, dict):
        review_data = {}
    existing_documents = _session_documents()
    return validate_order(
        review_data,
        document_hash=document_hash,
        session_documents=existing_documents,
        current_document_id=document_id,
    )


def _warning_signature(validation: ValidationResult) -> tuple[tuple[object, ...], ...]:
    return tuple(
        (
            issue.field_name,
            issue.explanation,
            issue.extracted_value,
            issue.expected_value,
            issue.line_number,
        )
        for issue in validation.warnings
    )


def _calculate_line_amount(
    review_data: dict[str, Any],
    line_number: int,
    currency: str,
) -> Decimal | None:
    items = review_data.get("line_items")
    if not isinstance(items, list) or not 1 <= line_number <= len(items):
        return None
    item = items[line_number - 1]
    if not isinstance(item, dict):
        return None
    try:
        quantity = Decimal(str(item.get("quantity", "")).strip().replace(",", ""))
        unit_price = Decimal(str(item.get("unit_price", "")).strip().replace(",", ""))
    except (InvalidOperation, ValueError):
        return None
    if not quantity.is_finite() or not unit_price.is_finite():
        return None
    places = 0 if currency.strip().upper() in {"JPY", "KRW", "¥"} else 2
    quantum = Decimal(1).scaleb(-places)
    return (quantity * unit_price).quantize(quantum, rounding=ROUND_HALF_UP)


def _render_validation_issues(
    document_id: str,
    review_data: dict[str, Any],
    validation: ValidationResult,
) -> None:
    if validation.status == "blocked":
        st.error("Resolve the blocking issues below before this document can be approved.")
    elif validation.status == "needs_attention":
        st.warning("Review the warnings below before confirming this document.")
    else:
        st.success("The available checks passed. Compare every value with the original PDF.")

    summary = st.columns(3)
    summary[0].metric("Checks passed", validation.checks_passed)
    summary[1].metric("Issues to fix", len(validation.errors))
    summary[2].metric("Warnings", len(validation.warnings))

    for issue in validation.issues:
        _render_validation_issue(document_id, review_data, issue)


def _render_validation_issue(
    document_id: str,
    review_data: dict[str, Any],
    issue: ValidationIssue,
) -> None:
    label = issue.field_name.replace("_", " ").capitalize()
    if issue.line_number is not None:
        label = f"Product line {issue.line_number} · {label}"
    message = f"**{label}:** {issue.explanation} {issue.suggested_action}"
    if issue.expected_value is not None:
        message += f" Calculated comparison value: {issue.expected_value}."
    if issue.severity == "error":
        st.error(message)
    elif issue.severity == "warning":
        st.warning(message)
    else:
        st.info(message)

    if (
        issue.field_name != "line_amount"
        or issue.severity != "error"
        or issue.line_number is None
    ):
        return
    line_number = issue.line_number
    expected_amount = _calculate_line_amount(
        review_data,
        line_number,
        str(review_data.get("currency", "")),
    )
    if expected_amount is None:
        return
    expected_text = str(expected_amount)
    checkbox_key = _widget_key(document_id, f"confirm_line_amount_{line_number}")
    st.checkbox(
        f"I confirm the printed line amount should be replaced with {expected_text}.",
        key=checkbox_key,
    )
    st.button(
        f"Use calculated amount for line {line_number}",
        key=_widget_key(document_id, f"apply_line_amount_{line_number}"),
        disabled=not st.session_state.get(checkbox_key, False),
        on_click=_queue_line_amount,
        args=(document_id, line_number, expected_text),
    )


def _render_review_controls(
    document_id: str,
    review_data: dict[str, Any],
    original_ai_extraction: dict[str, Any],
    validation: ValidationResult,
    *,
    approval_blocked: bool = False,
) -> None:
    signature = _warning_signature(validation)
    signature_key = "review_warning_signature"
    if st.session_state.get(signature_key) != signature:
        st.session_state[signature_key] = signature
        st.session_state[_widget_key(document_id, "warning_ack")] = False

    st.markdown("#### Your decision")
    reviewer_password_key = _widget_key(document_id, "reviewer_password")
    clear_reviewer_password_key = _widget_key(
        document_id,
        "clear_reviewer_password",
    )
    if st.session_state.pop(clear_reviewer_password_key, False):
        st.session_state[reviewer_password_key] = ""
    reviewer_email = st.text_input(
        "Reviewer work email",
        key=_widget_key(document_id, "reviewer_email"),
        placeholder="Enter your employee account",
    )
    reviewer_password = st.text_input(
        "Reviewer password",
        type="password",
        key=reviewer_password_key,
    )
    approver_password_key = _widget_key(document_id, "approver_password")
    clear_password_key = _widget_key(document_id, "clear_approver_password")
    if st.session_state.pop(clear_password_key, False):
        st.session_state[approver_password_key] = ""
    approver_email = st.text_input(
        "Approver work email",
        key=_widget_key(document_id, "approver_email"),
        placeholder="Enter an authorized manager or administrator account",
    )
    approver_password = st.text_input(
        "Approver password",
        type="password",
        key=approver_password_key,
    )
    authorization_methods = {
        "Employee signature": "employee_signature",
        "Registered company seal": "company_seal",
        "Employee signature and company seal": "signature_and_seal",
    }
    method_label = st.selectbox(
        "Authorization method",
        options=list(authorization_methods),
        key=_widget_key(document_id, "authorization_method"),
    )
    authorization_method = authorization_methods[method_label]
    confirm_key = _widget_key(document_id, "confirm")
    if confirm_key not in st.session_state:
        st.session_state[confirm_key] = False
    st.checkbox(
        "I have checked the fields and product lines against the original PDF.",
        key=confirm_key,
    )
    warnings_acknowledged = True
    if validation.warnings:
        warning_key = _widget_key(document_id, "warning_ack")
        if warning_key not in st.session_state:
            st.session_state[warning_key] = False
        st.checkbox(
            "I reviewed the warnings and understand what still needs attention.",
            key=warning_key,
        )
        warnings_acknowledged = bool(st.session_state.get(warning_key, False))

    employee_confirmed = bool(st.session_state.get(confirm_key, False))
    warnings_acknowledged = warnings_acknowledged or not validation.warnings
    reviewer_can_submit = (
        employee_confirmed
        and bool(reviewer_email.strip())
        and bool(reviewer_password)
        and not approval_blocked
        and st.session_state.get(PERSISTED_STATUS_KEY) != "Awaiting Approval"
    )
    if st.button(
        "Save review",
        disabled=not reviewer_can_submit,
        key=_widget_key(document_id, "save_review"),
    ):
        try:
            reviewer = authenticate(
                reviewer_email,
                reviewer_password,
                "127.0.0.1",
            )
            if reviewer["role"] not in {
                "client",
                "officer",
                "manager",
                "organization_admin",
                "admin",
                "super_admin",
            }:
                raise ApprovalError("Your account cannot review purchase orders.")
            document = get_document(document_id)
            if document is None:
                raise DocumentStoreError("The purchase order could not be loaded.")
            if reviewer["role"] not in {"admin", "super_admin"} and (
                reviewer.get("organization_id") != document.get("organization_id")
            ):
                raise ApprovalError("The reviewer does not belong to this organization.")
            if reviewer["role"] == "manager" and not can_access_employee_document(
                reviewer,
                document.get("uploaded_by_user_id"),
            ):
                raise ApprovalError("The document is outside the manager's assigned team.")
            saved = save_document_review(
                document_id=document_id,
                expected_revision_id=str(st.session_state.get(REVISION_ID_KEY)),
                original_ai_extraction=original_ai_extraction,
                reviewed_data=review_data,
                validation_summary=_validation_summary(validation),
                corrections=st.session_state.get(CORRECTION_HISTORY_KEY, []),
                organization_id=str(document["organization_id"]),
                reviewer_user_id=str(reviewer["user_id"]),
            )
        except HTTPException as exc:
            st.session_state[clear_reviewer_password_key] = True
            detail = exc.detail
            st.error(
                str(detail.get("message") or "Reviewer authentication failed.")
                if isinstance(detail, dict)
                else str(detail)
            )
        except (ApprovalError, DocumentStoreError, StaleRevisionError) as exc:
            st.session_state[clear_reviewer_password_key] = True
            st.error(str(exc))
        else:
            st.session_state[REVISION_ID_KEY] = saved["revision_id"]
            st.session_state[REVISION_NUMBER_KEY] = saved["revision_number"]
            st.session_state[PERSISTED_STATUS_KEY] = saved["status"]
            st.session_state[clear_reviewer_password_key] = True
            if saved["status"] == "Awaiting Approval":
                st.success("Review saved. This document is awaiting approval from an authorized employee.")
            else:
                st.warning("Review saved, but blocking validation issues must be resolved before approval.")
    signature_consent = st.checkbox(
        "I explicitly consent to apply the selected saved employee signature and/or company seal.",
        key=_widget_key(document_id, "signature_consent"),
    )
    can_submit = can_approve(
        validation,
        employee_confirmed=employee_confirmed,
        warnings_acknowledged=warnings_acknowledged,
    ) and bool(approver_email.strip()) and bool(approver_password) and not approval_blocked
    can_submit = can_submit and st.session_state.get(PERSISTED_STATUS_KEY) == "Awaiting Approval"
    if st.button(
        "Approve and prepare Excel",
        type="primary",
        disabled=not can_submit,
        key=_widget_key(document_id, "approve"),
    ):
        try:
            approver = authenticate(
                approver_email,
                approver_password,
                "127.0.0.1",
            )
            if approver["role"] not in {
                "manager",
                "organization_admin",
                "admin",
                "super_admin",
            }:
                raise ApprovalError("Your role cannot approve purchase orders.")
            document = get_document(document_id)
            if document is None:
                raise DocumentStoreError("The purchase order could not be loaded.")
            if approver["role"] not in {"admin", "super_admin"} and (
                approver.get("organization_id") != document.get("organization_id")
            ):
                raise ApprovalError("The approver does not belong to this organization.")
            if approver["role"] == "manager" and not can_access_employee_document(
                approver,
                document.get("uploaded_by_user_id"),
            ):
                raise ApprovalError("The document is outside the manager's assigned team.")
            signature = get_user_signature(str(approver["user_id"]))
            seal = get_organization_seal(str(document["organization_id"]))
            uses_signature = authorization_method in {
                "employee_signature",
                "signature_and_seal",
            }
            uses_seal = authorization_method in {
                "company_seal",
                "signature_and_seal",
            }
            if uses_signature and not signature:
                raise ApprovalError(
                    "No employee signature is saved. Set it up in My Profile first."
                )
            if uses_seal and not seal:
                raise ApprovalError(
                    "No company seal is registered for this organization."
                )
            record = approve_document(
                document_id=document_id,
                revision_id=str(st.session_state.get(REVISION_ID_KEY)),
                employee_name=str(approver["full_name"]),
                validation_summary=_validation_summary(validation),
                employee_confirmed=employee_confirmed,
                warnings_acknowledged=warnings_acknowledged,
                organization_id=str(document["organization_id"]),
                approved_by_user_id=str(approver["user_id"]),
                authorization={
                    "method": authorization_method,
                    "signature_consent": signature_consent,
                    "signature_data": signature.get("image_data") if uses_signature else None,
                    "signature_mime_type": signature.get("mime_type") if uses_signature else None,
                    "seal_data": seal.get("image_data") if uses_seal else None,
                    "seal_mime_type": seal.get("mime_type") if uses_seal else None,
                    "authorized_by_user_id": str(approver["user_id"]),
                    "authorized_by_name": str(approver["full_name"]),
                    "authorized_by_employee_id": approver.get("employee_id"),
                    "authorized_by_role": str(approver["role"]),
                },
            )
        except HTTPException as exc:
            st.session_state[clear_password_key] = True
            detail = exc.detail
            message = (
                str(detail.get("message") or "Approver authentication failed.")
                if isinstance(detail, dict)
                else str(detail)
            )
            st.error(message)
        except (ApprovalError, DocumentStoreError) as exc:
            st.session_state[clear_password_key] = True
            st.error(str(exc))
        else:
            st.session_state[APPROVAL_KEY] = create_approval(
                review_data,
                approved_at=record.get("approval_timestamp")
                or datetime.now(timezone.utc).isoformat(timespec="seconds"),
                validation=validation,
                employee_confirmed=employee_confirmed,
                warnings_acknowledged=warnings_acknowledged,
            )
            st.session_state[clear_password_key] = True
            st.session_state[DECISION_KEY] = None
            st.session_state[PERSISTED_STATUS_KEY] = "Approved"
            st.session_state[REVIEW_MODE_KEY] = "complete"
            st.rerun()

    action_columns = st.columns(2)
    with action_columns[0]:
        if st.button("Defer for later", key=_widget_key(document_id, "defer")):
            try:
                defer_document(
                    document_id=document_id,
                    revision_id=str(st.session_state.get(REVISION_ID_KEY)),
                    employee_name=approver_email.strip() or None,
                )
            except DocumentStoreError as exc:
                st.error(str(exc))
            else:
                st.session_state[DECISION_KEY] = {
                    "status": "Deferred",
                    "decided_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                }
                st.info("Saved for later. This purchase order still needs review.")
    with action_columns[1]:
        reject_reason = st.text_input(
            "Reason for rejection",
            key=_widget_key(document_id, "reject_reason"),
            placeholder="Required to reject",
        )
        if st.button(
            "Reject document",
            disabled=not reject_reason.strip()
            or st.session_state.get(PERSISTED_STATUS_KEY) != "Needs Review",
            key=_widget_key(document_id, "reject"),
        ):
            try:
                reject_document(
                    document_id=document_id,
                    revision_id=str(st.session_state.get(REVISION_ID_KEY)),
                    employee_name=approver_email.strip() or "Not provided",
                    reason=reject_reason,
                )
            except (ApprovalError, DocumentStoreError, ValueError) as exc:
                st.error(str(exc))
            else:
                st.session_state[APPROVAL_KEY] = None
                st.session_state[DECISION_KEY] = {"status": "Rejected"}
                st.session_state[PERSISTED_STATUS_KEY] = "Rejected"
                st.info("Purchase order rejected. The decision is saved locally.")

    if st.session_state.pop("review_approval_invalidated", False):
        st.warning(
            "This edit created a new revision. The earlier approval remains in history, "
            "but the current revision needs review."
        )


def _render_correction_history() -> None:
    history = st.session_state.get(CORRECTION_HISTORY_KEY, [])
    if not isinstance(history, list) or not history:
        return
    with st.expander("Saved correction history"):
        st.dataframe(
            [
                {
                    "Field": item.get("field_name"),
                    "Product line": item.get("line_number"),
                    "Previous value": item.get("original_value"),
                    "Corrected value": item.get("corrected_value"),
                    "Changed at": item.get("timestamp"),
                }
                for item in history
                if isinstance(item, dict)
            ],
            hide_index=True,
            use_container_width=True,
        )


def _render_timing(result: ExtractionResult) -> None:
    now = time.time()
    pdf_read = st.session_state.get(PDF_READ_SECONDS_KEY)
    workflow_started = st.session_state.get(WORKFLOW_STARTED_KEY)
    review_started = st.session_state.get(REVIEW_STARTED_KEY)
    processing_metrics = st.session_state.get(PROCESSING_METRICS_KEY)
    rows = [
        {
            "Measure": "PDF reading",
            "Duration": (
                f"{pdf_read:.2f} seconds"
                if isinstance(pdf_read, (int, float))
                else "Not recorded"
            ),
        },
        {
            "Measure": "Deterministic field parsing",
            "Duration": f"{result.deterministic_parse_seconds:.3f} seconds",
        },
        {
            "Measure": "Field extraction",
            "Duration": f"{result.processing_seconds:.2f} seconds",
        },
    ]
    if result.ai_processing_seconds:
        rows.append(
            {
                "Measure": f"AI processing ({result.model})",
                "Duration": f"{result.ai_processing_seconds:.2f} seconds",
            }
        )
    else:
        rows.append(
            {
                "Measure": "AI processing",
                "Duration": "Not needed; deterministic fields were complete",
            }
        )
    if isinstance(processing_metrics, dict):
        rows.extend(
            [
                {
                    "Measure": "Financial validation",
                    "Duration": (
                        f"{float(processing_metrics['validation_seconds']):.3f} seconds "
                        f"({processing_metrics['validation_status']})"
                    ),
                },
                {
                    "Measure": "Total processing (PDF read, extraction, validation)",
                    "Duration": (
                        f"{float(processing_metrics['total_processing_seconds']):.2f} seconds"
                    ),
                },
            ]
        )
    if result.performance is not None:
        performance = result.performance
        rows.extend(
            [
                {
                    "Measure": "Ollama model load",
                    "Duration": (
                        f"{performance.model_load_seconds:.2f} seconds"
                        if performance.model_load_seconds is not None
                        else "Not reported"
                    ),
                },
                {
                    "Measure": "Prompt evaluation",
                    "Duration": (
                        f"{performance.prompt_evaluation_seconds:.2f} seconds"
                        if performance.prompt_evaluation_seconds is not None
                        else "Not reported"
                    ),
                },
                {
                    "Measure": "Token generation",
                    "Duration": (
                        f"{performance.token_generation_seconds:.2f} seconds"
                        if performance.token_generation_seconds is not None
                        else "Not reported"
                    ),
                },
                {
                    "Measure": "Ollama request",
                    "Duration": f"{performance.request_elapsed_seconds:.2f} seconds",
                },
            ]
        )
    if isinstance(review_started, (int, float)):
        rows.append(
            {
                "Measure": "Elapsed since review opened",
                "Duration": f"{max(0.0, now - review_started):.1f} seconds",
            }
        )
    if isinstance(workflow_started, (int, float)):
        rows.append(
            {
                "Measure": "Total elapsed (includes time away)",
                "Duration": f"{max(0.0, now - workflow_started):.1f} seconds",
            }
        )
    with st.expander("Processing and review timing"):
        st.dataframe(rows, hide_index=True, use_container_width=True)
        st.caption(
            "Review timing is elapsed wall-clock time, not active employee time. "
            "No time-savings estimate is calculated."
        )


def _render_business_duplicate_choice(result: ExtractionResult) -> bool:
    duplicate = st.session_state.get(BUSINESS_DUPLICATE_KEY)
    if not isinstance(duplicate, dict) or st.session_state.get(PERSISTED_KEY):
        return False

    st.warning(
        "A purchase order with the same buyer and PO number is already in this workspace. "
        "Choose whether this is an updated version or open the existing record."
    )
    st.caption(
        f"Existing record: {duplicate.get('purchase_order_number') or 'PO number not set'} · "
        f"{duplicate.get('customer') or 'Buyer not set'} · {duplicate.get('status')}"
    )
    left, right = st.columns(2)
    with left:
        if st.button(
            "Open existing record",
            key="open_existing_business_duplicate",
            use_container_width=True,
        ):
            st.session_state[HISTORY_SELECTED_DOCUMENT_KEY] = duplicate["document_id"]
            st.session_state["pending_navigation"] = "Document History"
            st.rerun()
    with right:
        if st.button(
            "Continue as revised purchase order",
            type="primary",
            key="confirm_business_revision",
            use_container_width=True,
        ):
            review_data = st.session_state.get(REVIEW_DATA_KEY)
            if not isinstance(review_data, dict):
                st.error("Review details are unavailable. Try processing the PDF again.")
                return True
            try:
                _persist_new_document(
                    result,
                    review_data,
                    parent_document_id=str(duplicate["document_id"]),
                )
            except DocumentStoreError as exc:
                st.error(str(exc))
            else:
                st.session_state.pop(BUSINESS_DUPLICATE_KEY, None)
                st.rerun()
    return True


def _business_duplicate_needs_confirmation(
    document_id: str,
    review_data: dict[str, Any],
) -> bool:
    if st.session_state.get(PARENT_DOCUMENT_ID_KEY):
        return False
    duplicate = find_business_duplicate(
        str(review_data.get("purchase_order_number") or ""),
        str(review_data.get("buyer_customer_name") or ""),
        exclude_document_id=document_id,
    )
    if not duplicate:
        return False
    st.warning(
        "This PO number and buyer match another saved purchase order. "
        "Confirm that this document is a revised version before approval."
    )
    st.caption(
        f"Existing record: {duplicate.get('purchase_order_number')} · "
        f"{duplicate.get('customer')} · {duplicate.get('status')}"
    )
    if st.button(
        "Confirm as revised purchase order",
        key=_widget_key(document_id, "confirm_revision_link"),
    ):
        try:
            link_revised_purchase_order(
                document_id=document_id,
                parent_document_id=str(duplicate["document_id"]),
            )
        except DocumentStoreError as exc:
            st.error(str(exc))
        else:
            st.session_state[PARENT_DOCUMENT_ID_KEY] = duplicate["document_id"]
            st.rerun()
    return True


def _render_completion(document_id: str, result: ExtractionResult) -> None:
    document = get_document(document_id)
    if document is None:
        st.error("The approved purchase order could not be loaded from local storage.")
        return
    revision = document.get("current_revision")
    if (
        document.get("status") != "Approved"
        or revision is None
        or document.get("current_revision_id") != document.get("approved_revision_id")
    ):
        st.warning("The current revision is not approved. Review it before exporting.")
        st.session_state[REVIEW_MODE_KEY] = "edit"
        return

    _render_progress(active_step=3)
    st.success("Document approved successfully.")
    st.markdown(
        '<div class="notice-card"><b>Ready for Excel</b>'
        "<p>This workbook will contain only the currently approved revision. "
        "You can make a later edit, but that will create a new revision requiring approval.</p></div>",
        unsafe_allow_html=True,
    )
    reviewed = revision.get("reviewed_data") or {}
    current_corrections = [
        item
        for item in document.get("corrections", [])
        if item.get("revision_id") == revision.get("revision_id")
    ]
    summary = st.columns(3)
    completion_metrics = (
        ("PO number", reviewed.get("purchase_order_number") or "Not provided"),
        ("Customer", reviewed.get("buyer_customer_name") or "Not provided"),
        ("Products", str(len(reviewed.get("line_items") or []))),
        ("Grand total", _format_money(reviewed.get("grand_total"), str(reviewed.get("currency") or ""))),
        ("Currency", reviewed.get("currency") or "Not provided"),
        ("Corrections", str(len(current_corrections))),
    )
    for column, (label, value) in zip(summary * 2, completion_metrics):
        column.metric(label, value)
    st.caption(
        f"Approved {document.get('approval_timestamp') or 'date not recorded'} · "
        f"Revision {revision.get('revision_number')} · "
        f"AI extraction {result.processing_seconds:.2f} seconds"
    )

    cached = st.session_state.get(EXCEL_BYTES_KEY)
    if not (
        isinstance(cached, dict)
        and cached.get("document_id") == document_id
        and cached.get("revision_id") == revision.get("revision_id")
    ):
        cached = None
    if cached is None:
        try:
            workbook_bytes = create_excel_workbook(document_id)
        except (ExportNotAllowedError, DocumentStoreError) as exc:
            st.error(str(exc))
        else:
            safe_stem = re.sub(
                r"[^A-Za-z0-9._-]+",
                "_",
                Path(str(document["document_name"])).stem,
            ).strip("._")
            cached = {
                "document_id": document_id,
                "revision_id": revision["revision_id"],
                "bytes": workbook_bytes,
                "filename": f"{safe_stem or 'purchase-order'}_approved.xlsx",
            }
            st.session_state[EXCEL_BYTES_KEY] = cached
    if cached is not None:
        st.download_button(
            "Download Excel",
            data=cached["bytes"],
            file_name=cached["filename"],
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            type="primary",
            key=_widget_key(document_id, "download_excel"),
        )
        st.caption(
            "Workbook generation is recorded in the activity history. "
            "The application does not claim that a file was saved or opened."
        )

    action_columns = st.columns(2)
    with action_columns[0]:
        if st.button(
            "View Document History",
            key=_widget_key(document_id, "view_history"),
        ):
            _open_existing_document(document_id)
            st.rerun()
    with action_columns[1]:
        st.button(
            "Process Another Document",
            on_click=_queue_new_upload,
            key=_widget_key(document_id, "new_upload"),
        )
    with st.expander("More actions"):
        if st.button(
            "Edit approved data",
            key=_widget_key(document_id, "edit_approved"),
        ):
            st.session_state[REVIEW_MODE_KEY] = "edit"
            st.rerun()


def _render_review(
    content: bytes,
    digest: str,
    preview: Any,
    result: ExtractionResult,
) -> None:
    document_id = st.session_state.get(ACTIVE_DOCUMENT_ID_KEY)
    if not isinstance(document_id, str):
        return
    _apply_pending_reset(document_id)
    _apply_pending_line_amount(document_id)

    if (
        st.session_state.get(PERSISTED_STATUS_KEY) == "Approved"
        and st.session_state.get(REVIEW_MODE_KEY) != "edit"
    ):
        _render_completion(document_id, result)
        return

    st.markdown(
        '<div class="notice-card"><b>Extracted details need your verification</b>'
        "<p>Compare every value with the original purchase order. Your review and "
        "approval are saved locally; only an approved revision can be exported.</p></div>",
        unsafe_allow_html=True,
    )
    st.caption(
        f"Extraction method: {result.model} · Revision "
        f"{st.session_state.get(REVISION_NUMBER_KEY, 1)} · "
        f"Status: {st.session_state.get(PERSISTED_STATUS_KEY, 'Needs Review')}"
    )
    _render_progress(active_step=2)

    original_column, review_column = st.columns([0.85, 1.15], gap="large")
    with original_column:
        st.markdown("#### Original purchase order")
        document_name = str(
            st.session_state.get(ACTIVE_DOCUMENT_NAME_KEY) or "Purchase order.pdf"
        )
        _render_pdf_preview_card(
            content,
            document_name,
            preview,
            preview_state_key=_widget_key(document_id, "pdf_preview_open"),
            page_state_key=_widget_key(document_id, "pdf_page"),
        )

    with review_column:
        st.markdown("#### Extracted details")
        st.caption("Review and correct each value before deciding what to do.")
        review_data = st.session_state.get(REVIEW_DATA_KEY)
        if not isinstance(review_data, dict):
            st.error("Review details are unavailable. Try processing this document again.")
            return
        updated = _capture_text_fields(document_id, review_data)
        _update_review_state(document_id, digest, updated)
        review_data = st.session_state[REVIEW_DATA_KEY]

        st.markdown("#### Financial summary")
        currency = str(review_data.get("currency", "")).strip()
        financial_columns = st.columns(3)
        for index, (label, field_name) in enumerate(_FINANCIAL_FIELDS):
            column = financial_columns[index % len(financial_columns)]
            column.metric(label, _format_money(review_data.get(field_name), currency))
        st.caption(
            "These are editable source values. Any calculated comparisons are shown "
            "separately and are never inserted automatically."
        )

        validation = _validation_for(document_id, digest)
        try:
            _persist_current_review(document_id, result, validation)
        except (DocumentStoreError, StaleRevisionError) as exc:
            st.error(str(exc))
            st.info("Reload this purchase order from Document History before editing again.")
            return
        review_data = st.session_state[REVIEW_DATA_KEY]
        duplicate_unresolved = _business_duplicate_needs_confirmation(
            document_id,
            review_data,
        )
        _render_validation_issues(document_id, review_data, validation)
        _render_review_controls(
            document_id,
            review_data,
            result.purchase_order.model_dump(mode="json"),
            validation,
            approval_blocked=duplicate_unresolved,
        )

    _render_correction_history()
    _render_timing(result)
    if st.session_state.get(REVIEW_MODE_KEY) == "edit" and st.button(
        "Reset corrections to the original AI suggestions",
        key=_widget_key(document_id, "reset"),
    ):
        _queue_review_reset()
        st.rerun()
    if (
        st.session_state.get(PERSISTED_STATUS_KEY) == "Approved"
        and st.session_state.get(REVIEW_MODE_KEY) == "edit"
        and st.button(
            "Return to approved summary",
            key=_widget_key(document_id, "return_to_approved"),
        )
    ):
        st.session_state[REVIEW_MODE_KEY] = "complete"
        st.rerun()
    st.button(
        "Upload another purchase order",
        on_click=_queue_new_upload,
        key=_widget_key(document_id, "new_upload"),
    )


def _cancel_resume() -> None:
    st.session_state.pop(RESUME_DOCUMENT_ID_KEY, None)
    _clear_current_document_state()
    st.session_state[UPLOAD_NONCE_KEY] = int(
        st.session_state.get(UPLOAD_NONCE_KEY, 0)
    ) + 1


def _open_existing_document(document_id: str) -> None:
    st.session_state[HISTORY_SELECTED_DOCUMENT_KEY] = document_id
    st.session_state["pending_navigation"] = "Document History"


def render() -> None:
    if st.session_state.pop(PENDING_NEW_UPLOAD_KEY, False):
        st.session_state.pop(RESUME_DOCUMENT_ID_KEY, None)
        st.session_state.pop(BUSINESS_DUPLICATE_KEY, None)
        _clear_current_document_state()
        st.session_state[UPLOAD_NONCE_KEY] = int(
            st.session_state.get(UPLOAD_NONCE_KEY, 0)
        ) + 1
    pending_resume = st.session_state.pop(PENDING_RESUME_DOCUMENT_ID_KEY, None)
    if isinstance(pending_resume, str):
        _clear_current_document_state()
        st.session_state[RESUME_DOCUMENT_ID_KEY] = pending_resume
        st.session_state[UPLOAD_NONCE_KEY] = int(
            st.session_state.get(UPLOAD_NONCE_KEY, 0)
        ) + 1

    render_section_header("Upload → Review → Export")
    st.caption("Add a PDF, verify every suggested field, then export the approved revision.")
    st.caption(
        "Privacy note: this workspace may be synchronized by OneDrive. Use only "
        "documents approved for this location."
    )

    uploader_key = f"purchase_order_file_{st.session_state.get(UPLOAD_NONCE_KEY, 0)}"
    uploaded_file = st.file_uploader(
        "Drop your purchase order PDF here or browse files",
        type=["pdf"],
        accept_multiple_files=False,
        help="PDF only · Up to 20 MB · The file is processed on this device.",
        key=uploader_key,
    )
    if uploaded_file is None:
        resume_document_id = st.session_state.get(RESUME_DOCUMENT_ID_KEY)
        if isinstance(resume_document_id, str):
            st.info(
                "Re-upload the original PDF to continue this review. Source PDFs are not "
                "stored in the local database."
            )
            st.button("Cancel and return to upload", on_click=_cancel_resume)
            _render_progress(active_step=1)
            return
        _clear_current_document_state()
        _render_progress(active_step=1)
        st.markdown(
            '<div class="upload-note"><b>What happens next?</b>'
            "<span>Purchase order fields are parsed locally first. The local model is used "
            "only when information is missing or ambiguous.</span></div>",
            unsafe_allow_html=True,
        )
        return

    content = uploaded_file.getvalue()
    digest = hashlib.sha256(content).hexdigest()
    if st.session_state.get(UPLOAD_HASH_KEY) != digest:
        _clear_current_document_state()
        st.session_state[UPLOAD_HASH_KEY] = digest
        resume_document_id = st.session_state.get(RESUME_DOCUMENT_ID_KEY)
        st.session_state[ACTIVE_DOCUMENT_ID_KEY] = (
            resume_document_id if isinstance(resume_document_id, str) else str(uuid.uuid4())
        )
        st.session_state[WORKFLOW_STARTED_KEY] = time.time()
    st.session_state[ACTIVE_DOCUMENT_NAME_KEY] = uploaded_file.name
    document_id = st.session_state.get(ACTIVE_DOCUMENT_ID_KEY)
    if not isinstance(document_id, str):
        document_id = str(uuid.uuid4())
        st.session_state[ACTIVE_DOCUMENT_ID_KEY] = document_id

    existing_document = find_document_by_hash(digest)
    resume_document_id = st.session_state.get(RESUME_DOCUMENT_ID_KEY)
    if isinstance(resume_document_id, str):
        if (
            existing_document is None
            or existing_document.get("document_id") != resume_document_id
        ):
            st.warning(
                "This PDF does not match the saved purchase order selected for review. "
                "Choose the original file or cancel and upload a different document."
            )
            st.button("Cancel review", on_click=_cancel_resume)
            return
        if not isinstance(st.session_state.get(EXTRACTION_RESULT_KEY), ExtractionResult):
            try:
                loaded = _load_persisted_review(resume_document_id, digest)
            except DocumentStoreError as exc:
                st.error(str(exc))
                return
            if not loaded:
                st.error("This saved purchase order has no reviewable revision.")
                return
        st.session_state.pop(RESUME_DOCUMENT_ID_KEY, None)
    elif existing_document and existing_document.get("document_id") != document_id:
        st.warning("This exact PDF has already been processed.")
        st.caption(
            f"{existing_document.get('purchase_order_number') or 'PO number not set'} · "
            f"{existing_document.get('customer') or 'Buyer not set'} · "
            f"{existing_document.get('status')}"
        )
        existing_column, new_column = st.columns(2)
        with existing_column:
            if st.button("Open existing record", type="primary"):
                _open_existing_document(str(existing_document["document_id"]))
                st.rerun()
        with new_column:
            st.button(
                "Upload another purchase order",
                on_click=_queue_new_upload,
            )
        return

    cached_pdf_info = st.session_state.get(PDF_INFO_KEY)
    if (
        isinstance(cached_pdf_info, dict)
        and cached_pdf_info.get("digest") == digest
        and isinstance(cached_pdf_info.get("info"), PdfDocumentInfo)
    ):
        preview = cached_pdf_info["info"]
    else:
        pdf_started = time.perf_counter()
        try:
            preview = read_pdf_document(content)
        except ValueError as exc:
            _render_progress(active_step=1)
            st.error(str(exc))
            return
        st.session_state[PDF_READ_SECONDS_KEY] = time.perf_counter() - pdf_started
        st.session_state[PDF_INFO_KEY] = {"digest": digest, "info": preview}

    extraction_result = st.session_state.get(EXTRACTION_RESULT_KEY)
    has_result = (
        isinstance(extraction_result, ExtractionResult)
        and st.session_state.get(EXTRACTION_HASH_KEY) == digest
    )
    progress_placeholder = st.empty()
    if not has_result:
        with progress_placeholder.container():
            _render_progress(active_step=1)
    if not has_result:
        if preview.is_scanned:
            st.warning(
                "This looks like a scanned or image-only PDF. Scanned document support is "
                "not available yet; OCR is not active."
            )
        elif not preview.text.strip():
            st.warning(
                "No selectable text was found in this PDF. Upload a text-based purchase order; "
                "OCR is not available yet."
            )

    if has_result:
        if _render_business_duplicate_choice(extraction_result):
            return
        _render_review(content, digest, preview, extraction_result)
        return

    preview_column, action_column = st.columns([1, 1], gap="large")
    with preview_column:
        st.markdown("#### Original document")
        _render_pdf_preview_card(
            content,
            uploaded_file.name,
            preview,
            preview_state_key=_widget_key(document_id, "pdf_preview_open"),
            page_state_key=_widget_key(document_id, "pdf_page"),
        )
    with action_column:
        st.markdown("#### Ready to process")
        if preview.is_scanned or not preview.text.strip():
            st.info("A text-based PDF is needed before purchase order details can be extracted.")
        else:
            st.markdown(
                "The PDF stays on this device. Text and table values are parsed locally; "
                "Qwen2.5 is used only if information is missing or ambiguous."
            )
        error = st.session_state.get(EXTRACTION_ERROR_KEY)
        processing_state = st.session_state.get(PROCESSING_HASH_KEY)
        is_processing = False
        processing_age = 0.0
        recovered_processing = False
        if isinstance(processing_state, dict) and processing_state.get("digest") == digest:
            started_at = processing_state.get("started_at")
            if isinstance(started_at, (int, float)):
                processing_age = max(0.0, time.time() - float(started_at))
            else:
                processing_age = float("inf")
            try:
                configured_timeout = get_ollama_timeout_seconds()
            except OllamaError:
                configured_timeout = OLLAMA_TIMEOUT_SECONDS
            if processing_age <= configured_timeout + 15:
                is_processing = True
            else:
                st.session_state.pop(PROCESSING_HASH_KEY, None)
                st.session_state[EXTRACTION_ERROR_KEY] = (
                    "The previous processing attempt exceeded its request deadline. "
                    "The processing lock was cleared; retry this document."
                )
                error = st.session_state[EXTRACTION_ERROR_KEY]
                recovered_processing = True
        elif isinstance(processing_state, str):
            st.session_state.pop(PROCESSING_HASH_KEY, None)
            recovered_processing = True

        if recovered_processing:
            st.warning(
                "An interrupted processing state was cleared. The uploaded PDF remains "
                "available for a safe retry."
            )
        if is_processing:
            st.info(
                "Document processing is already in progress "
                f"({processing_age:.1f} seconds elapsed)."
            )
        if error:
            st.error(error)
            st.caption(
                "The uploaded PDF and any deterministic fields already recovered are kept. "
                "You can retry after the timeout or memory issue is resolved."
            )
            partial_extraction = st.session_state.get(PARTIAL_EXTRACTION_KEY)
            if isinstance(partial_extraction, PurchaseOrder):
                with st.expander("Recovered fields retained for this document"):
                    st.json(partial_extraction.model_dump(exclude_none=True))
        process_clicked = st.button(
            "Retry processing" if error else "Process document",
            type="primary",
            disabled=preview.is_scanned or not preview.text.strip() or is_processing,
            key="process_purchase_order",
        )
        if process_clicked:
            progress_placeholder.empty()
            with progress_placeholder.container():
                _render_progress(active_step=2)
            document_text = preview.text
            is_scanned = preview.is_scanned
            del preview, content, uploaded_file
            _process_document(document_text, is_scanned, digest)
            st.rerun()
