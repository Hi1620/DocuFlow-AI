from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import logging
import threading
import time
import traceback
from typing import Any
import uuid

from backend.config import (
    MAX_STAGED_UPLOAD_BYTES,
    STAGED_UPLOAD_TTL_SECONDS,
    local_data_directory,
)
from modules.ai_engine import OllamaError, PurchaseOrder, extract_purchase_order
from modules.gemini_backup import configuration_status
from modules.database import (
    DuplicateDocumentError,
    create_document_record,
    find_business_duplicate,
    find_document_by_hash,
    get_document,
    organization_external_ai_enabled,
    record_document_processing_metadata,
    save_document_submission,
)
from modules.review_workflow import purchase_order_for_review, record_corrections
from modules.validator import validate_order


logger = logging.getLogger(__name__)
_ACTIVE_STATES = {"queued", "reading_document", "extracting", "validating"}
_TERMINAL_STATES = {
    "ready_for_review",
    "awaiting_approval",
    "correction_required",
    "approved",
    "rejected",
    "failed",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _review_data(value: object) -> dict[str, Any]:
    if hasattr(value, "model_dump"):
        data = value.model_dump(mode="python")
    elif isinstance(value, dict):
        data = dict(value)
    else:
        raise ValueError("Reviewed purchase-order data must be an object.")
    for item in data.get("line_items", []) or []:
        if isinstance(item, dict) and "product_name" in item:
            item.setdefault("product_description", item.pop("product_name"))
    return data


def _validation_summary(validation: Any) -> dict[str, Any]:
    issues = [asdict(issue) for issue in validation.issues]
    errors = sum(issue["severity"] == "error" for issue in issues)
    warnings = sum(issue["severity"] == "warning" for issue in issues)
    return {
        "status": validation.status,
        "checks_passed": validation.checks_passed,
        "error_count": errors,
        "warning_count": warnings,
        "issues": issues,
    }


def _processing_metadata(
    job: ProcessingJob,
    validation: dict[str, Any],
) -> dict[str, Any]:
    return {
        "provider": job.provider,
        "fallback_reason": job.fallback_reason,
        "duration_seconds": job.timings.get("ai_extraction_duration"),
        "fallback_duration_seconds": job.timings.get(
            "external_fallback_duration_seconds", 0.0
        ),
        "validation": {
            "status": validation["status"],
            "error_count": validation["error_count"],
            "warning_count": validation["warning_count"],
        },
    }


@dataclass
class ProcessingJob:
    document_id: str
    organization_id: str
    revision_id: str
    document_name: str
    document_hash: str
    pdf_info: Any
    pdf_reading_seconds: float
    content_path: str
    file_size_bytes: int
    uploaded_by_user_id: str | None = None
    user_comment: str = ""
    external_processing_authorized: bool = False
    processed_by_user_id: str | None = None
    created_at: float = field(default_factory=time.monotonic)
    status: str = "uploaded"
    stage: str = "Uploaded"
    updated_at: str = field(default_factory=_utc_now)
    updated_at_monotonic: float = field(default_factory=time.monotonic)
    completed_stages: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    model: str | None = None
    provider: str = "local"
    fallback_reason: str | None = None
    review_flags: tuple[str, ...] = ()
    timings: dict[str, float] = field(default_factory=dict)
    extraction_data: dict[str, Any] | None = None
    reviewed_data: dict[str, Any] | None = None
    validation: dict[str, Any] | None = None
    duplicate_candidate: dict[str, Any] | None = None
    parent_document_id: str | None = None
    benchmark_run_id: str | None = None
    benchmark_model_loaded_before_run: bool | None = None
    future: Any = field(default=None, repr=False)


class ProcessingService:
    """Bounded, single-worker coordinator for local document extraction."""

    def __init__(self) -> None:
        self._jobs: dict[str, ProcessingJob] = {}
        self._lock = threading.RLock()
        self._executor = ThreadPoolExecutor(
            max_workers=1,
            thread_name_prefix="docuflow-inference",
        )
        self._closed = False

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            executor = self._executor
            self._closed = True
        executor.shutdown(wait=True, cancel_futures=True)

    def _expire_jobs(self, now: float) -> None:
        expired = [
            document_id
            for document_id, job in self._jobs.items()
            if job.status in _TERMINAL_STATES
            and now - job.updated_at_monotonic > STAGED_UPLOAD_TTL_SECONDS
        ]
        for document_id in expired:
            del self._jobs[document_id]

    def status_counts(self, organization_id: str | None = None) -> dict[str, int]:
        with self._lock:
            self._expire_jobs(time.monotonic())
            counts: dict[str, int] = {}
            for job in self._jobs.values():
                if organization_id is not None and job.organization_id != organization_id:
                    continue
                counts[job.status] = counts.get(job.status, 0) + 1
            return counts

    def _staged_bytes(self) -> int:
        return sum(
            job.file_size_bytes
            for job in self._jobs.values()
            if job.status not in _TERMINAL_STATES
        )

    def create_upload(
        self,
        *,
        organization_id: str,
        document_name: str,
        document_hash: str,
        uploaded_by_user_id: str | None = None,
        user_comment: str = "",
        external_processing_authorized: bool = False,
        pdf_info: Any,
        pdf_reading_seconds: float,
        content: bytes,
        benchmark_run_id: str | None = None,
        benchmark_model_loaded_before_run: bool | None = None,
    ) -> ProcessingJob:
        with self._lock:
            self._expire_jobs(time.monotonic())
            if self._staged_bytes() + len(content) > MAX_STAGED_UPLOAD_BYTES:
                raise BufferError(
                    "The local processing queue is full. Wait for a document to finish "
                    "or retry after its staged copy expires."
                )
            duplicate = find_document_by_hash(
                document_hash,
                organization_id=organization_id,
            )
            if duplicate is not None:
                raise DuplicateDocumentError(str(duplicate["document_id"]))
            document_id = str(uuid.uuid4())
            upload_directory = local_data_directory() / "uploads"
            upload_directory.mkdir(parents=True, exist_ok=True)
            content_path = upload_directory / f"{document_id}.pdf"
            with content_path.open("xb") as staged_file:
                staged_file.write(content)
            job = ProcessingJob(
                document_id=document_id,
                organization_id=organization_id,
                revision_id=str(uuid.uuid4()),
                document_name=document_name,
                document_hash=document_hash,
                pdf_info=pdf_info,
                pdf_reading_seconds=pdf_reading_seconds,
                content_path=str(content_path),
                file_size_bytes=len(content),
                uploaded_by_user_id=uploaded_by_user_id,
                user_comment=user_comment,
                external_processing_authorized=external_processing_authorized,
                created_at=time.monotonic() - pdf_reading_seconds,
                benchmark_run_id=benchmark_run_id,
                benchmark_model_loaded_before_run=benchmark_model_loaded_before_run,
                timings={"pdf_reading_duration": pdf_reading_seconds},
                completed_stages=[
                    {
                        "stage": "Reading PDF",
                        "duration_seconds": pdf_reading_seconds,
                    }
                ],
            )
            try:
                if uploaded_by_user_id is None:
                    raise ValueError("An authenticated employee is required to upload documents.")
                save_document_submission(
                    document_id=document_id,
                    organization_id=organization_id,
                    uploaded_by_user_id=uploaded_by_user_id,
                    user_comment=user_comment,
                    external_processing_authorized=external_processing_authorized,
                )
            except Exception:
                content_path.unlink(missing_ok=True)
                raise
            self._jobs[document_id] = job
            return job

    def get_job(
        self,
        document_id: str,
        organization_id: str | None = None,
    ) -> ProcessingJob | None:
        with self._lock:
            self._expire_jobs(time.monotonic())
            job = self._jobs.get(document_id)
            if (
                job is not None
                and organization_id is not None
                and job.organization_id != organization_id
            ):
                return None
            return job

    def start_processing(
        self,
        document_id: str,
        *,
        organization_id: str | None = None,
        parent_document_id: str | None = None,
        processed_by_user_id: str | None = None,
    ) -> tuple[ProcessingJob, bool]:
        with self._lock:
            job = self._jobs.get(document_id)
            if job is None or (
                organization_id is not None
                and job.organization_id != organization_id
            ):
                raise KeyError(document_id)
            if job.status in _ACTIVE_STATES:
                return job, False
            if job.status == "ready_for_review":
                return job, False
            if job.status in {
                "awaiting_approval",
                "correction_required",
                "approved",
                "rejected",
            }:
                return job, False
            if job.benchmark_run_id:
                from modules.benchmark import begin_ai_processing

                begin_ai_processing(
                    job.benchmark_run_id,
                    organization_id=job.organization_id,
                )
            if self._closed:
                self._executor = ThreadPoolExecutor(
                    max_workers=1,
                    thread_name_prefix="docuflow-inference",
                )
                self._closed = False
            job.status = "queued"
            job.stage = "Queued for local processing"
            job.error = None
            job.parent_document_id = parent_document_id
            job.processed_by_user_id = processed_by_user_id
            job.updated_at = _utc_now()
            job.updated_at_monotonic = time.monotonic()
            job.future = self._executor.submit(self._run_job, document_id)
            return job, True

    def _set_stage(self, job: ProcessingJob, status: str, stage: str) -> None:
        with self._lock:
            job.status = status
            job.stage = stage
            job.updated_at = _utc_now()
            job.updated_at_monotonic = time.monotonic()

    def _run_job(self, document_id: str) -> None:
        job = self.get_job(document_id)
        if job is None:
            return
        started = time.perf_counter()
        try:
            # The validated text was read during upload; this stage records that
            # concrete work before handing it to the extraction engine.
            if job.pdf_info is None:
                raise ValueError("The uploaded PDF could not be read.")
            self._set_stage(job, "extracting", "Extracting purchase order fields")
            extraction = extract_purchase_order(
                job.pdf_info.text,
                on_stage=lambda value: self._set_stage(job, "extracting", value),
                allow_external_fallback=(
                    job.external_processing_authorized
                    and not job.benchmark_run_id
                    and configuration_status()["enabled"]
                    and organization_external_ai_enabled(job.organization_id)
                ),
            )
            original_data = purchase_order_for_review(extraction.purchase_order)
            job.model = extraction.model
            job.provider = extraction.provider
            job.fallback_reason = extraction.fallback_reason
            job.review_flags = extraction.review_flags
            job.extraction_data = original_data
            job.reviewed_data = original_data
            job.timings["ai_extraction_duration"] = extraction.processing_seconds
            job.timings["external_fallback_duration_seconds"] = (
                extraction.fallback_duration_seconds
            )
            job.timings["extraction_wall_clock_duration"] = (
                time.perf_counter() - started
            )
            if job.benchmark_run_id:
                from dataclasses import asdict

                from modules.benchmark import save_ai_extraction, save_ai_review

                extraction_metrics = (
                    asdict(extraction.performance)
                    if extraction.performance is not None
                    else {}
                )
                extraction_metrics["api_document_id"] = job.document_id
                save_ai_extraction(
                    job.benchmark_run_id,
                    original_data,
                    initial_reviewed_data=original_data,
                    pdf_reading_duration_seconds=job.pdf_reading_seconds,
                    ai_extraction_duration_seconds=extraction.processing_seconds,
                    model_name=extraction.model,
                    model_loaded_before_run=job.benchmark_model_loaded_before_run,
                    ollama_metrics=extraction_metrics,
                    organization_id=job.organization_id,
                )
                save_ai_review(
                    job.benchmark_run_id,
                    original_data,
                    [],
                    organization_id=job.organization_id,
                )

            validation_started = time.perf_counter()
            self._set_stage(job, "validating", "Validating financial information")
            validation_result = validate_order(
                original_data,
                document_hash=job.document_hash,
            )
            validation = _validation_summary(validation_result)
            for flag in job.review_flags:
                validation["issues"].append(
                    {
                        "field_name": "ai_extraction",
                        "severity": "warning",
                        "explanation": flag,
                        "suggested_action": (
                            "Review the affected values against the source purchase order."
                        ),
                        "extracted_value": None,
                        "expected_value": None,
                        "line_number": None,
                    }
                )
                validation["warning_count"] += 1
            if job.review_flags and validation["status"] == "checks_passed":
                validation["status"] = "needs_attention"
            job.validation = validation
            job.timings["validation_duration"] = (
                time.perf_counter() - validation_started
            )
            duplicate = find_business_duplicate(
                str(original_data.get("purchase_order_number") or ""),
                str(original_data.get("buyer_customer_name") or ""),
                exclude_document_id=job.document_id,
                organization_id=job.organization_id,
            )
            if duplicate is not None:
                if job.parent_document_id != duplicate["document_id"]:
                    job.duplicate_candidate = {
                        "document_id": duplicate["document_id"],
                        "purchase_order_number": duplicate.get(
                            "purchase_order_number"
                        ),
                        "buyer_customer_name": duplicate.get("customer"),
                        "status": duplicate.get("status"),
                    }
                    job.validation = validation
                    self._set_stage(
                        job,
                        "ready_for_review",
                        "Ready for review — confirm whether this is a revised purchase order",
                    )
                    return
                parent_document_id = str(duplicate["document_id"])
            elif job.parent_document_id:
                raise ValueError(
                    "The selected source purchase order does not match this document."
                )
            else:
                parent_document_id = None

            job.timings["total_workflow_duration"] = (
                time.monotonic() - job.created_at
            )
            self._persist_job(job, original_data, validation, parent_document_id)
            self._set_stage(job, "ready_for_review", "Ready for review")
        except OllamaError as exc:
            logger.warning("Document AI request failed (%s)", type(exc).__name__)
            partial = exc.partial_purchase_order or PurchaseOrder.model_validate({})
            job.extraction_data = purchase_order_for_review(partial)
            job.reviewed_data = job.extraction_data
            job.provider = exc.fallback_provider or "ollama"
            job.fallback_reason = exc.fallback_reason
            job.timings["external_fallback_duration_seconds"] = (
                exc.fallback_duration_seconds
            )
            job.timings["ai_extraction_duration"] = (
                time.perf_counter() - started
            )
            job.review_flags = (
                "Local extraction failed; complete or correct the fields manually.",
            )
            job.error = str(exc)
            self._preserve_partial_extraction(job)
            self._set_stage(job, "failed", "Processing failed")
            self._fail_benchmark(job, str(exc))
        except Exception as exc:
            logger.error(
                "Document processing failed (%s)\n%s",
                type(exc).__name__,
                "".join(traceback.format_tb(exc.__traceback__)).rstrip(),
            )
            job.error = (
                str(exc)
                if isinstance(exc, (ValueError, OSError))
                else f"An unexpected processing error occurred ({type(exc).__name__})."
            )
            self._preserve_partial_extraction(job)
            self._set_stage(job, "failed", "Processing failed")
            self._fail_benchmark(job, job.error)
        finally:
            job.timings["total_processing_duration"] = (
                time.perf_counter() - started
            )
            job.updated_at = _utc_now()
            job.updated_at_monotonic = time.monotonic()

    @staticmethod
    def _fail_benchmark(job: ProcessingJob, message: str) -> None:
        if not job.benchmark_run_id:
            return
        from modules.benchmark import fail_ai_run

        fail_ai_run(
            job.benchmark_run_id,
            message,
            organization_id=job.organization_id,
        )

    def _persist_job(
        self,
        job: ProcessingJob,
        reviewed_data: dict[str, Any],
        validation: dict[str, Any],
        parent_document_id: str | None,
    ) -> None:
        existing = get_document(
            job.document_id,
            organization_id=job.organization_id,
        )
        if existing is not None:
            from modules.database import save_document_review

            active_revision_id = str(existing["current_revision_id"])
            job.revision_id = active_revision_id
            save_document_review(
                document_id=job.document_id,
                expected_revision_id=active_revision_id,
                original_ai_extraction=(
                    existing.get("original_ai_extraction") or reviewed_data
                ),
                reviewed_data=reviewed_data,
                validation_summary=validation,
                timings=job.timings,
                organization_id=job.organization_id,
            )
            if job.uploaded_by_user_id:
                record_document_processing_metadata(
                    job.document_id,
                    job.organization_id,
                    job.processed_by_user_id or job.uploaded_by_user_id,
                    _processing_metadata(job, validation),
                )
            return
        try:
            create_document_record(
                document_id=job.document_id,
                revision_id=job.revision_id,
                document_name=job.document_name,
                document_hash=job.document_hash,
                original_ai_extraction=job.extraction_data or reviewed_data,
                reviewed_data=reviewed_data,
                validation_summary=validation,
                timings=job.timings,
                parent_document_id=parent_document_id,
                organization_id=job.organization_id,
                uploaded_by_user_id=job.uploaded_by_user_id,
                processed_by_user_id=job.processed_by_user_id,
                processing_metadata=_processing_metadata(job, validation),
            )
        except DuplicateDocumentError as exc:
            raise ValueError(
                f"This PDF has already been processed as document {exc.existing_document_id}."
            ) from exc

    def _preserve_partial_extraction(self, job: ProcessingJob) -> None:
        if job.extraction_data is None or get_document(
            job.document_id, organization_id=job.organization_id
        ) is not None:
            return
        validation = _validation_summary(
            validate_order(
                job.extraction_data,
                document_hash=job.document_hash,
            )
        )
        for flag in job.review_flags:
            validation["issues"].append(
                {
                    "field_name": "ai_extraction",
                    "severity": "warning",
                    "explanation": flag,
                    "suggested_action": (
                        "Review the affected values against the source purchase order."
                    ),
                    "extracted_value": None,
                    "expected_value": None,
                    "line_number": None,
                }
            )
            validation["warning_count"] += 1
        if job.review_flags and validation["status"] == "checks_passed":
            validation["status"] = "needs_attention"
        duplicate = find_business_duplicate(
            str(job.extraction_data.get("purchase_order_number") or ""),
            str(job.extraction_data.get("buyer_customer_name") or ""),
            organization_id=job.organization_id,
        )
        if duplicate is not None:
            job.duplicate_candidate = {
            "document_id": duplicate["document_id"],
            "purchase_order_number": duplicate.get("purchase_order_number"),
            "buyer_customer_name": duplicate.get("customer"),
            "status": duplicate.get("status"),
            }
            job.validation = validation
            return
        try:
            job.timings["total_workflow_duration"] = (
            time.monotonic() - job.created_at
            )
            self._persist_job(
            job,
            job.extraction_data,
            validation,
            parent_document_id=None,
            )
        except Exception as exc:
            logger.error(
                "Partial extraction could not be saved (%s)\n%s",
                type(exc).__name__,
                "".join(traceback.format_tb(exc.__traceback__)).rstrip(),
            )
            job.error = (
            f"{job.error or 'Processing failed.'} "
            "Partial extracted fields could not be saved to the local database."
            )
            return
        job.validation = validation

    def save_review(
        self,
        document_id: str,
        reviewed_data: object,
        *,
        parent_document_id: str | None = None,
        expected_revision_id: str | None = None,
        reviewer_user_id: str | None = None,
    ) -> dict[str, Any]:
        job = self.get_job(document_id)
        if job is None:
            raise ValueError("The document is not ready for review.")
        current_document = get_document(
            document_id,
            organization_id=job.organization_id,
        )
        if job.status != "ready_for_review" and current_document is None:
            raise ValueError("The document is not ready for review.")
        data = _review_data(reviewed_data)
        validation_result = validate_order(data, document_hash=job.document_hash)
        validation = _validation_summary(validation_result)
        duplicate = find_business_duplicate(
            str(data.get("purchase_order_number") or ""),
            str(data.get("buyer_customer_name") or ""),
            exclude_document_id=document_id,
            organization_id=job.organization_id,
        )
        if duplicate is not None:
            if parent_document_id != duplicate["document_id"]:
                raise ValueError(
                    "Confirm the matching purchase order as the source before saving."
                )
        elif parent_document_id:
            raise ValueError(
                "The selected source purchase order does not match this document."
            )

        from modules.database import save_document_review

        original_data = job.extraction_data or data
        if current_document is None:
            original_validation = _validation_summary(
                validate_order(original_data, document_hash=job.document_hash)
            )
            self._persist_job(
                job,
                original_data,
                original_validation,
                parent_document_id,
            )
            current_document = get_document(document_id)
        elif parent_document_id is None:
            parent_document_id = current_document.get("parent_document_id")
        if current_document is None:
            raise RuntimeError("The uploaded purchase order could not be saved.")
        active_revision_id = str(current_document["current_revision_id"])
        if expected_revision_id and expected_revision_id != active_revision_id:
            from modules.database import StaleRevisionError

            raise StaleRevisionError(
                "This purchase order changed in another session. Reload it before editing."
            )
        previous_data = (
            job.reviewed_data
            or current_document.get("current_revision", {}).get("reviewed_data")
            or original_data
        )
        correction_history = [
            {
                "field_name": item.get("field_name"),
                "original_value": item.get("original_value"),
                "corrected_value": item.get("corrected_value"),
                "line_number": item.get("line_index"),
                "timestamp": item.get("corrected_at"),
            }
            for item in current_document.get("corrections", [])
        ]
        corrections = record_corrections(
            original_data,
            previous_data,
            data,
            correction_history,
            _utc_now(),
        )
        save_document_review(
            document_id=document_id,
            expected_revision_id=active_revision_id,
            original_ai_extraction=original_data,
            reviewed_data=data,
            validation_summary=validation,
            corrections=corrections,
            timings=job.timings,
            organization_id=job.organization_id,
            reviewer_user_id=reviewer_user_id,
        )
        saved = get_document(document_id, organization_id=job.organization_id)
        if saved is None:
            raise RuntimeError("The reviewed purchase order could not be loaded.")
        job.reviewed_data = data
        job.validation = validation
        job.revision_id = str(saved["current_revision_id"])
        job.duplicate_candidate = None
        if saved.get("status") == "Needs Review":
            self._set_stage(job, "ready_for_review", "Ready for review")
        if job.benchmark_run_id:
            from modules.benchmark import save_ai_review

            save_ai_review(
                job.benchmark_run_id,
                data,
                [
                    {
                        **item,
                        "line_number": item.get("line_index"),
                    }
                    for item in saved.get("corrections", [])
                ],
                organization_id=job.organization_id,
            )
        return saved

    def update_job_state(
        self,
        document_id: str,
        status: str,
        stage: str,
        organization_id: str | None = None,
    ) -> None:
        job = self.get_job(document_id, organization_id)
        if job is not None:
            self._set_stage(job, status, stage)

    def status_payload(self, job: ProcessingJob) -> dict[str, Any]:
        elapsed = max(0.0, time.monotonic() - job.created_at)
        return {
            "document_id": job.document_id,
            "document_name": job.document_name,
            "status": job.status,
            "stage": job.stage,
            "elapsed_seconds": elapsed,
            "stage_timings": dict(job.timings),
            "error": job.error,
            "user_comment": job.user_comment,
            "model": job.model,
            "provider": job.provider,
            "fallback_reason": job.fallback_reason,
            "review_flags": list(job.review_flags),
            "is_scanned": bool(
                getattr(job.pdf_info, "is_scanned", False)
            ),
            "completed_stages": list(job.completed_stages),
            "duplicate_candidate": job.duplicate_candidate,
            "extraction_data": job.extraction_data,
            "reviewed_data": job.reviewed_data,
            "validation": job.validation,
            "document": get_document(
                job.document_id,
                organization_id=job.organization_id,
            ),
        }

    def preview(self, document_id: str, page_number: int) -> tuple[bytes, int]:
        from modules.pdf_reader import render_pdf_page

        job = self.get_job(document_id)
        if job is None:
            raise KeyError(document_id)
        content_path = (local_data_directory() / "uploads" / f"{job.document_id}.pdf").resolve()
        expected_directory = (local_data_directory() / "uploads").resolve()
        if content_path.parent != expected_directory or not content_path.is_file():
            raise FileNotFoundError("The staged PDF is no longer available.")
        image = render_pdf_page(content_path.read_bytes(), page_number)
        return image, int(job.pdf_info.page_count)


def filtered_document_rows(
    *,
    search: str | None,
    status: str | None,
    date_from: str | None,
    date_to: str | None,
    sort_by: str,
    order: str,
    page: int,
    page_size: int,
    organization_id: str | None = None,
    user_ids: list[str] | None = None,
) -> dict[str, Any]:
    from modules.database import query_documents

    return query_documents(
        search=search,
        status=status,
        date_from=date_from,
        date_to=date_to,
        sort_by=sort_by,
        order=order,
        page=page,
        page_size=page_size,
        organization_id=organization_id,
        user_ids=user_ids,
    )
