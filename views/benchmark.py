"""Employee-facing manual and AI-assisted benchmark workflows."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import html
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from modules.ai_engine import (
    OLLAMA_MODEL,
    OllamaError,
    PurchaseOrder,
    extract_purchase_order,
    get_ollama_timeout_seconds,
)
from modules.benchmark import (
    BenchmarkError,
    begin_ai_processing,
    complete_ai_run,
    complete_manual_timer,
    fail_ai_run,
    get_benchmark_run,
    list_benchmark_runs,
    list_completed_manual_runs,
    load_expected_extractions,
    save_ai_extraction,
    save_ai_review,
    start_ai_run,
    start_manual_run,
    update_benchmark_run,
    inspect_model_loaded,
    record_user_reported_manual_duration,
)
from modules.excel_export import (
    ExportNotAllowedError,
    create_benchmark_workbook,
    create_blank_purchase_order_template,
)
from modules.pdf_reader import PdfDocumentInfo, read_pdf_document, render_pdf_page
from modules.review_workflow import (
    can_approve,
    purchase_order_for_review,
    record_corrections,
)
from modules.validator import validate_order

MANUAL_RUN_KEY = "benchmark_manual_active_run_id"
AI_RUN_KEY = "benchmark_ai_active_run_id"
AI_DIGEST_KEY = "benchmark_ai_upload_digest"
AI_UPLOAD_NONCE_KEY = "benchmark_ai_upload_nonce"
AI_WORKBOOK_KEY = "benchmark_ai_workbook"
AI_PREVIEW_VISIBLE_KEY_PREFIX = "benchmark_ai_preview_visible_"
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
_LINE_FIELDS = (
    "item_number",
    "product_description",
    "quantity",
    "unit_of_measurement",
    "unit_price",
    "line_amount",
)


def _sample_label(name: str) -> str:
    return name.replace(".pdf", "").replace("_", " ").title()


def _seconds_since(timestamp: str) -> float:
    started = datetime.fromisoformat(timestamp)
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    return max(0.0, time.time() - started.timestamp())


def _sample_names() -> list[str]:
    return list(load_expected_extractions())


def render_manual_benchmark() -> None:
    st.markdown("#### Manual baseline")
    st.write(
        "Use the PDF and blank Excel template without AI. Enter and check the purchase "
        "order, save the workbook, then stop the timer."
    )
    samples = _sample_names()
    active_id = st.session_state.get(MANUAL_RUN_KEY)
    active_run = (
        get_benchmark_run(str(active_id))
        if isinstance(active_id, str)
        else None
    )
    if active_run is None:
        active_run = next(
            (
                run
                for run in list_benchmark_runs()
                if run["processing_method"] == "manual"
                and run["status"] == "in_progress"
            ),
            None,
        )
        if active_run:
            st.session_state[MANUAL_RUN_KEY] = active_run["run_id"]

    sample = (
        str(active_run["sample_document_reference"])
        if active_run is not None
        else st.selectbox(
            "Fictional purchase order",
            samples,
            format_func=_sample_label,
            key="benchmark_manual_sample",
        )
    )
    if active_run is None:
        sample_path = Path(__file__).resolve().parents[1] / "sample_data" / sample
        expected = load_expected_extractions()[sample]
        line_count = len(expected.get("line_items") or [])
        left, right = st.columns(2)
        with left:
            st.download_button(
                "Download fictional purchase order",
                data=sample_path.read_bytes(),
                file_name=sample,
                mime="application/pdf",
                key="benchmark_manual_sample_pdf",
            )
        with right:
            st.download_button(
                "Download blank Excel template",
                data=create_blank_purchase_order_template(line_count),
                file_name=f"{Path(sample).stem}_manual_template.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="benchmark_manual_template",
            )
        st.caption(
            "The template uses the same three worksheets and business fields as the "
            "approved DocuFlow workbook. It contains no extracted values."
        )
        if st.button("Start manual timer", type="primary", key="benchmark_start_manual"):
            try:
                run = start_manual_run(sample)
            except BenchmarkError as exc:
                st.error(str(exc))
            else:
                st.session_state[MANUAL_RUN_KEY] = run["run_id"]
                st.rerun()
    else:
        elapsed = _seconds_since(str(active_run["started_at"]))
        st.info(
            f"Timer running for {_sample_label(sample)} · "
            f"{elapsed:.0f} seconds elapsed (wall-clock)."
        )
        st.caption(
            "Open the downloaded PDF and template, complete the manual entry without AI, "
            "check and save the workbook, then confirm below. Time away is included."
        )
        completed_without_ai = st.checkbox(
            "I entered, checked, and saved the workbook without AI assistance.",
            key=f"benchmark_manual_confirm_{active_run['run_id']}",
        )
        if st.button(
            "Stop timer and record manual result",
            type="primary",
            disabled=not completed_without_ai,
            key=f"benchmark_stop_manual_{active_run['run_id']}",
        ):
            try:
                completed = complete_manual_timer(
                    active_run["run_id"],
                    _seconds_since(str(active_run["started_at"])),
                )
            except BenchmarkError as exc:
                st.error(str(exc))
            else:
                st.session_state.pop(MANUAL_RUN_KEY, None)
                st.success(
                    f"Recorded {completed['manual_entry_duration_seconds']:.1f} seconds "
                    "as an app-timed elapsed measurement."
                )
                st.rerun()

    st.markdown("##### Enter an externally measured duration")
    st.caption(
        "Use this only when the manual task was completed and timed outside DocuFlow. "
        "The value is marked user-reported, not app-measured."
    )
    with st.form("benchmark_external_manual_form"):
        external_sample = st.selectbox(
            "Sample document",
            samples,
            format_func=_sample_label,
            key="benchmark_external_sample",
        )
        external_seconds = st.number_input(
            "Manual duration in seconds",
            min_value=0.0,
            value=0.0,
            step=15.0,
            help="Enter an actual completed measurement; zero is not accepted.",
        )
        time_basis = st.selectbox(
            "Reported time basis",
            ("active_work", "elapsed_wall_clock"),
            format_func=lambda value: (
                "Active task time" if value == "active_work" else "Elapsed wall-clock time"
            ),
        )
        submitted = st.form_submit_button("Record user-reported duration")
    if submitted:
        try:
            run = record_user_reported_manual_duration(
                external_sample,
                external_seconds,
                time_basis=time_basis,
            )
        except BenchmarkError as exc:
            st.error(str(exc))
        else:
            st.success(
                f"Recorded {run['manual_entry_duration_seconds']:.1f} seconds as a "
                "user-reported manual result."
            )
            st.rerun()


def _resume_review_run() -> dict[str, Any] | None:
    if isinstance(st.session_state.get(AI_RUN_KEY), str):
        run = get_benchmark_run(st.session_state[AI_RUN_KEY])
        if run and run["status"] in {"review_required", "completed"}:
            return run

    resumable = [
        run
        for run in list_benchmark_runs()
        if run["processing_method"] == "ai_assisted"
        and run["status"] == "review_required"
    ]
    if resumable:
        selected = st.selectbox(
            "Resume a saved AI review",
            options=[""] + [run["run_id"] for run in resumable],
            format_func=lambda run_id: (
                "Choose a saved run"
                if not run_id
                else (
                    f"{_sample_label(next(item['sample_document_reference'] for item in resumable if item['run_id'] == run_id))} "
                    f"· {run_id[:8]}"
                )
            ),
            key="benchmark_resume_ai_run",
        )
        if selected and st.button("Resume review", key="benchmark_resume_ai_button"):
            st.session_state[AI_RUN_KEY] = selected
            st.rerun()
    return None


def _reset_ai_run() -> None:
    run_id = st.session_state.get(AI_RUN_KEY)
    for key in (AI_RUN_KEY, AI_DIGEST_KEY, AI_WORKBOOK_KEY):
        st.session_state.pop(key, None)
    if isinstance(run_id, str):
        for key in (
            f"benchmark_ai_preview_{run_id}",
            f"{AI_PREVIEW_VISIBLE_KEY_PREFIX}{run_id}",
            f"{AI_PREVIEW_VISIBLE_KEY_PREFIX}{run_id}_page",
        ):
            st.session_state.pop(key, None)
    st.session_state[AI_UPLOAD_NONCE_KEY] = int(
        st.session_state.get(AI_UPLOAD_NONCE_KEY, 0)
    ) + 1
    st.rerun()


def _render_ai_download(run: Mapping[str, Any]) -> None:
    workbook_state = st.session_state.get(AI_WORKBOOK_KEY)
    if not isinstance(workbook_state, dict) or workbook_state.get("run_id") != run["run_id"]:
        try:
            workbook_bytes = create_benchmark_workbook(
                run_id=str(run["run_id"]),
                document_name=str(run["sample_document_reference"]),
                reviewed_data=run["reviewed_data"],
                corrections=run.get("correction_history") or [],
                approval_timestamp=str(run.get("approval_timestamp") or run["completed_at"]),
                ai_extraction_duration=float(run.get("ai_extraction_duration_seconds") or 0),
                approval_confirmed=True,
                warnings_acknowledged=True,
                benchmark_metrics=run,
            )
        except (ExportNotAllowedError, KeyError, TypeError, ValueError) as exc:
            st.error(f"The approved benchmark workbook could not be prepared: {exc}")
            return
        workbook_state = {"run_id": run["run_id"], "bytes": workbook_bytes}
        st.session_state[AI_WORKBOOK_KEY] = workbook_state
    st.download_button(
        "Download approved benchmark workbook",
        data=workbook_state["bytes"],
        file_name=f"{Path(str(run['sample_document_reference'])).stem}_benchmark_approved.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary",
        key=f"benchmark_ai_download_{run['run_id']}",
    )


def _clean_editor_value(value: object) -> object:
    try:
        if value is None or bool(pd.isna(value)):
            return None
    except (TypeError, ValueError):
        if value is None:
            return None
    return value


def _toggle_benchmark_preview(state_key: str) -> None:
    st.session_state[state_key] = not bool(st.session_state.get(state_key, False))


def _render_benchmark_preview(
    sample_path: Path,
    sample: str,
    run_id: str,
    info: PdfDocumentInfo,
) -> None:
    st.markdown(
        f'<div class="file-summary"><span class="file-badge">PDF</span>'
        f'<span><b>{html.escape(sample)}</b><small>'
        f'{info.file_size_bytes:,} bytes · {info.page_count} page(s)'
        f'</small></span></div>',
        unsafe_allow_html=True,
    )
    state_key = f"{AI_PREVIEW_VISIBLE_KEY_PREFIX}{run_id}"
    expanded = bool(st.session_state.get(state_key, False))
    st.button(
        "Hide preview" if expanded else "View preview",
        key=f"{state_key}_toggle",
        on_click=_toggle_benchmark_preview,
        args=(state_key,),
    )
    if not expanded:
        return
    page_number = st.number_input(
        "PDF page",
        min_value=1,
        max_value=info.page_count,
        step=1,
        key=f"{state_key}_page",
    )
    content = sample_path.read_bytes()
    try:
        image = render_pdf_page(content, int(page_number))
    except ValueError as exc:
        st.error(str(exc))
        return
    st.caption(f"{sample} · Page {int(page_number)} of {info.page_count}")
    st.image(image, use_container_width=True)


def _render_ai_review(run: dict[str, Any]) -> None:
    sample = str(run["sample_document_reference"])
    sample_path = Path(__file__).resolve().parents[1] / "sample_data" / sample

    if run["status"] == "completed":
        st.success(
            f"Benchmark complete · total end-to-end "
            f"{float(run['total_end_to_end_duration_seconds']):.1f} seconds."
        )
        st.caption(
            f"Raw AI accuracy: {float(run['raw_accuracy'] or 0):.1%} · "
            f"Final approved accuracy: {float(run['final_accuracy'] or 0):.1%} · "
            f"Corrections: {int(run.get('correction_count') or 0)}"
        )
        _render_ai_download(run)
        if st.button("Start another AI-assisted run", key="benchmark_new_after_complete"):
            _reset_ai_run()
        return

    raw = run.get("raw_extraction")
    if not isinstance(raw, dict):
        st.error("This benchmark run has no completed extraction to review.")
        return
    preview_key = f"benchmark_ai_preview_{run['run_id']}"
    preview = st.session_state.get(preview_key)
    if not isinstance(preview, dict):
        try:
            info = read_pdf_document(sample_path.read_bytes())
        except (OSError, ValueError) as exc:
            st.error(f"The fictional sample PDF could not be reopened: {exc}")
            return
        preview = {
            "text": info.text,
            "page_count": info.page_count,
            "file_size_bytes": info.file_size_bytes,
            "is_scanned": info.is_scanned,
        }
        st.session_state[preview_key] = preview
    if bool(preview.get("is_scanned")):
        st.error("This benchmark requires a text-based fictional purchase order.")
        return
    try:
        original = purchase_order_for_review(PurchaseOrder.model_validate(raw))
    except (TypeError, ValueError) as exc:
        st.error(f"The saved extraction could not be opened for review: {exc}")
        return
    current = run.get("reviewed_data")
    if not isinstance(current, dict):
        current = original
    st.markdown(
        '<div class="notice-card"><b>Verify each value against the original PDF</b>'
        "<p>Corrections and approval remain part of this fictional benchmark record. "
        "Review time includes time away from the screen.</p></div>",
        unsafe_allow_html=True,
    )
    left, right = st.columns([0.85, 1.15], gap="large")
    with left:
        st.markdown(f"##### Original: {_sample_label(sample)}")
        st.caption(
            f"{int(preview['page_count'])} page(s) · "
            f"PDF read {float(run.get('pdf_reading_duration_seconds') or 0):.2f}s"
        )
        _render_benchmark_preview(
            sample_path,
            sample,
            str(run["run_id"]),
            PdfDocumentInfo(
                page_count=int(preview["page_count"]),
                first_page_text="",
                file_size_bytes=int(preview["file_size_bytes"]),
                text=str(preview.get("text") or ""),
                is_scanned=bool(preview.get("is_scanned")),
            ),
        )
    with right:
        st.markdown("##### Extracted details")
        review_key_prefix = f"benchmark_review_{run['run_id']}"
        updated = dict(current)
        with st.form(f"benchmark_review_form_{run['run_id']}"):
            columns = st.columns(2)
            for index, (label, field) in enumerate(_DETAIL_FIELDS):
                key = f"{review_key_prefix}_{field}"
                with columns[index % 2]:
                    updated[field] = st.text_input(
                        label,
                        value="" if current.get(field) is None else str(current[field]),
                        key=key,
                    )
            st.markdown("##### Product line items")
            line_key = f"{review_key_prefix}_line_items"
            line_frame = st.data_editor(
                pd.DataFrame(
                    [
                        {field: item.get(field, "") for field in _LINE_FIELDS}
                        for item in current.get("line_items") or []
                    ],
                    columns=list(_LINE_FIELDS),
                ),
                key=line_key,
                num_rows="dynamic",
                hide_index=True,
                use_container_width=True,
                column_config={
                    field: st.column_config.TextColumn(field.replace("_", " ").title())
                    for field in _LINE_FIELDS
                },
            )
            line_items = []
            for row in line_frame.to_dict(orient="records"):
                item = {field: _clean_editor_value(row.get(field)) for field in _LINE_FIELDS}
                if any(value is not None and str(value).strip() for value in item.values()):
                    line_items.append(item)
            updated["line_items"] = line_items
            financial_columns = st.columns(2)
            for index, (label, field) in enumerate(_FINANCIAL_FIELDS):
                key = f"{review_key_prefix}_{field}"
                with financial_columns[index % 2]:
                    updated[field] = st.text_input(
                        label,
                        value="" if current.get(field) is None else str(current[field]),
                        key=key,
                    )
            save_clicked = st.form_submit_button("Save reviewed fields")
        if save_clicked:
            corrections = record_corrections(
                original,
                current,
                updated,
                run.get("correction_history") or [],
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
            )
            try:
                run = save_ai_review(run["run_id"], updated, corrections)
            except BenchmarkError as exc:
                st.error(str(exc))
            else:
                st.success("Review changes saved to the benchmark record.")
                st.rerun()

        validation = validate_order(updated)
        st.markdown("##### Validation")
        st.caption(
            f"{len(validation.errors)} blocking issue(s) · "
            f"{len(validation.warnings)} warning(s) · "
            f"Raw AI accuracy denominator: "
            f"{int(run.get('raw_correct_field_count') or 0) + int(run.get('raw_incorrect_field_count') or 0) + int(run.get('raw_missing_field_count') or 0)} fields"
        )
        for issue in validation.issues:
            if issue.severity == "error":
                st.error(issue.explanation)
            elif issue.severity == "warning":
                st.warning(issue.explanation)
        reviewer = st.text_input(
            "Reviewer name",
            key=f"benchmark_reviewer_{run['run_id']}",
            placeholder="Required to record approval",
        )
        confirmed = st.checkbox(
            "I checked the reviewed fields against the original PDF.",
            key=f"benchmark_confirm_{run['run_id']}",
        )
        warnings_acknowledged = True
        if validation.warnings:
            warnings_acknowledged = st.checkbox(
                "I reviewed the warnings.",
                key=f"benchmark_warnings_{run['run_id']}",
            )
        if st.button(
            "Approve and generate benchmark Excel",
            type="primary",
            disabled=not can_approve(
                validation,
                employee_confirmed=confirmed,
                warnings_acknowledged=warnings_acknowledged,
            )
            or not reviewer.strip(),
            key=f"benchmark_approve_{run['run_id']}",
        ):
            approval_started = time.perf_counter()
            if not can_approve(
                validation,
                employee_confirmed=confirmed,
                warnings_acknowledged=warnings_acknowledged,
            ):
                st.error("Resolve blocking issues and confirm your review before approval.")
                return
            approval_timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
            approval_duration = time.perf_counter() - approval_started
            excel_started = time.perf_counter()
            try:
                workbook_bytes = create_benchmark_workbook(
                    run_id=str(run["run_id"]),
                    document_name=sample,
                    reviewed_data=updated,
                    corrections=run.get("correction_history") or [],
                    approval_timestamp=approval_timestamp,
                    ai_extraction_duration=float(
                        run.get("ai_extraction_duration_seconds") or 0
                    ),
                    approval_confirmed=True,
                    warnings_acknowledged=warnings_acknowledged,
                    benchmark_metrics=run,
                )
            except (ExportNotAllowedError, TypeError, ValueError) as exc:
                st.error(f"The benchmark workbook could not be generated: {exc}")
                return
            excel_duration = time.perf_counter() - excel_started
            try:
                save_ai_review(
                    str(run["run_id"]),
                    updated,
                    run.get("correction_history") or [],
                )
                completed = complete_ai_run(
                    str(run["run_id"]),
                    approval_timestamp=approval_timestamp,
                    approval_duration_seconds=approval_duration,
                    excel_generation_duration_seconds=excel_duration,
                )
            except BenchmarkError as exc:
                st.error(str(exc))
                return
            st.session_state[AI_WORKBOOK_KEY] = {
                "run_id": completed["run_id"],
                "bytes": workbook_bytes,
            }
            st.success("Benchmark revision approved and workbook prepared.")
            st.rerun()


def render_ai_benchmark() -> None:
    st.markdown("#### AI-assisted end-to-end benchmark")
    st.write(
        "Upload one of the bundled fictional PDFs, run a fresh local extraction, review "
        "and correct the details, approve them, then generate Excel."
    )
    try:
        processing_timeout = get_ollama_timeout_seconds()
    except OllamaError as exc:
        st.error(str(exc))
        return
    for pending in list_benchmark_runs():
        if pending["processing_method"] != "ai_assisted" or pending["status"] != "processing":
            continue
        last_update = pending.get("updated_at") or pending.get("started_at")
        if last_update and _seconds_since(str(last_update)) > processing_timeout + 180:
            fail_ai_run(
                str(pending["run_id"]),
                "Processing was interrupted before extraction completed. Start a new run to retry.",
            )
    run = _resume_review_run()
    if run is not None:
        st.session_state[AI_RUN_KEY] = run["run_id"]
        _render_ai_review(run)
        return

    active_id = st.session_state.get(AI_RUN_KEY)
    active_run = get_benchmark_run(active_id) if isinstance(active_id, str) else None
    if active_run and active_run["status"] == "failed":
        st.error(active_run.get("failure_message") or "This benchmark run did not complete.")
        if st.button("Retry with a new benchmark run", key="benchmark_ai_retry"):
            _reset_ai_run()
        return
    if active_run and active_run["status"] == "completed":
        _render_ai_review(active_run)
        return

    samples = _sample_names()
    sample = (
        str(active_run["sample_document_reference"])
        if active_run is not None
        else st.selectbox(
            "Fictional purchase order",
            samples,
            format_func=_sample_label,
            key="benchmark_ai_sample",
        )
    )
    manual_runs = list_completed_manual_runs(sample)
    pair_options = [""] + [run["run_id"] for run in manual_runs]
    paired_run_id = st.selectbox(
        "Manual baseline to pair with",
        options=pair_options,
        format_func=lambda run_id: (
            "Unpaired (time saved will not be calculated)"
            if not run_id
            else (
                f"{float(next(run for run in manual_runs if run['run_id'] == run_id)['manual_entry_duration_seconds']):.1f}s · "
                f"{next(run for run in manual_runs if run['run_id'] == run_id)['measurement_source']}"
            )
        ),
        key="benchmark_ai_pair",
    )
    if active_run is not None:
        paired_run_id = None
        st.info("Upload the selected fictional PDF to continue this fresh benchmark run.")
    if not paired_run_id:
        st.warning(
            "This AI-assisted run will be unpaired, so it will not contribute to time-saved "
            "reporting. You can pair it later from Business Reports after both runs are complete."
        )

    uploader_key = f"benchmark_ai_upload_{st.session_state.get(AI_UPLOAD_NONCE_KEY, 0)}"
    uploaded_file = st.file_uploader(
        "Upload the matching fictional purchase order PDF",
        type=["pdf"],
        accept_multiple_files=False,
        key=uploader_key,
        help="Only the exact bundled fictional sample is accepted for benchmark accuracy checks.",
    )
    if uploaded_file is None:
        st.caption(
            "The file must match the selected sample exactly. Benchmark data is stored "
            "separately from ordinary document records."
        )
        return

    content = uploaded_file.getvalue()
    expected_path = Path(__file__).resolve().parents[1] / "sample_data" / sample
    if uploaded_file.name != sample or not expected_path.is_file():
        st.error("Upload the selected fictional sample PDF from the sample_data folder.")
        return
    expected_bytes = expected_path.read_bytes()
    digest = hashlib.sha256(content).hexdigest()
    expected_digest = hashlib.sha256(expected_bytes).hexdigest()
    if digest != expected_digest:
        st.error("The uploaded PDF does not match the selected fictional benchmark sample.")
        return

    if active_run is None:
        try:
            active_run = start_ai_run(
                sample,
                paired_manual_run_id=paired_run_id or None,
            )
        except BenchmarkError as exc:
            st.error(str(exc))
            return
        st.session_state[AI_RUN_KEY] = active_run["run_id"]
        st.session_state[AI_DIGEST_KEY] = digest

    preview_key = f"benchmark_ai_preview_{active_run['run_id']}"
    preview = st.session_state.get(preview_key)
    if not isinstance(preview, dict):
        read_started = time.perf_counter()
        try:
            pdf_info = read_pdf_document(content)
        except ValueError as exc:
            fail_ai_run(active_run["run_id"], str(exc))
            st.error(str(exc))
            return
        if pdf_info.is_scanned or not pdf_info.text.strip():
            fail_ai_run(
                active_run["run_id"],
                "Scanned or image-only PDFs are not supported in this benchmark.",
            )
            st.error("This sample is not readable as text.")
            return
        pdf_reading_seconds = time.perf_counter() - read_started
        preview = {
            "text": pdf_info.text,
            "page_count": pdf_info.page_count,
            "file_size_bytes": pdf_info.file_size_bytes,
            "is_scanned": pdf_info.is_scanned,
        }
        st.session_state[preview_key] = preview
        active_run = update_benchmark_run(
            active_run["run_id"],
            {
                "pdf_reading_duration_seconds": pdf_reading_seconds,
                "status": "awaiting_upload",
            },
        )
    del content, expected_bytes
    _render_benchmark_preview(
        expected_path,
        sample,
        str(active_run["run_id"]),
        PdfDocumentInfo(
            page_count=int(preview["page_count"]),
            first_page_text="",
            file_size_bytes=int(preview["file_size_bytes"]),
            text=str(preview.get("text") or ""),
            is_scanned=bool(preview.get("is_scanned")),
        ),
    )

    if active_run["status"] == "processing":
        started = active_run.get("updated_at") or active_run.get("started_at")
        age_seconds = _seconds_since(str(started)) if started else 0
        if age_seconds > processing_timeout + 180:
            message = (
                "This benchmark was interrupted before extraction completed. "
                "Start a new run to retry."
            )
            fail_ai_run(active_run["run_id"], message)
            st.error(message)
            if st.button("Retry with a new benchmark run", key="benchmark_ai_stale_retry"):
                _reset_ai_run()
            return
        st.info(
            "Local AI extraction is running. Please wait; another request will not be started."
        )
    another_run_processing = any(
        candidate["processing_method"] == "ai_assisted"
        and candidate["status"] == "processing"
        and candidate["run_id"] != active_run["run_id"]
        for candidate in list_benchmark_runs()
    )
    if active_run["status"] == "awaiting_upload" and another_run_processing:
        st.info("Another benchmark extraction is running. Wait for it to finish before starting this one.")
    if (
        active_run["status"] == "awaiting_upload"
        and not another_run_processing
        and st.button(
            "Process this sample with local AI",
            type="primary",
            key=f"benchmark_process_{active_run['run_id']}",
        )
    ):
        try:
            active_run = begin_ai_processing(active_run["run_id"])
        except BenchmarkError as exc:
            st.error(str(exc))
            return
        with st.status("Processing fictional purchase order...", expanded=True) as progress:
            started_at = time.perf_counter()
            st.write("Reading document text prepared for this run.")
            st.write("Checking whether the local AI model is already loaded.")
            model_loaded = inspect_model_loaded(OLLAMA_MODEL)
            if model_loaded is False:
                st.write("Loading the local AI model.")
            elif model_loaded is True:
                st.write("The local AI model is ready.")
            else:
                st.write("Checking the local AI model.")
            st.write("Extracting purchase order details.")
            try:
                result = extract_purchase_order(str(preview["text"]))
                st.write("Validating extracted information.")
                initial_review = purchase_order_for_review(result.purchase_order)
                save_ai_extraction(
                    active_run["run_id"],
                    result.purchase_order.model_dump(mode="json"),
                    initial_reviewed_data=initial_review,
                    pdf_reading_duration_seconds=float(
                        active_run.get("pdf_reading_duration_seconds") or 0
                    ),
                    ai_extraction_duration_seconds=result.processing_seconds,
                    model_name=result.model,
                    model_loaded_before_run=model_loaded,
                    ollama_metrics=(
                        result.performance.__dict__
                        if result.performance is not None
                        else None
                    ),
                )
                preview["text"] = ""
                st.session_state[preview_key] = preview
            except OllamaError as exc:
                fail_ai_run(active_run["run_id"], str(exc))
                progress.update(state="error", label="Extraction could not be completed")
                st.error(str(exc))
                st.caption(
                    "Start a new benchmark run to retry. No partial result was saved as complete."
                )
                return
            except BenchmarkError as exc:
                fail_ai_run(active_run["run_id"], "Benchmark result could not be recorded.")
                progress.update(state="error", label="Benchmark result could not be recorded")
                st.error(str(exc))
                return
            progress.update(
                state="complete",
                label=(
                    "Extraction ready for review "
                    f"({time.perf_counter() - started_at:.1f} seconds)"
                ),
            )
        st.rerun()


def render_benchmark_workflows() -> None:
    manual_tab, ai_tab = st.tabs(["Manual baseline", "AI-assisted workflow"])
    with manual_tab:
        render_manual_benchmark()
    with ai_tab:
        render_ai_benchmark()
