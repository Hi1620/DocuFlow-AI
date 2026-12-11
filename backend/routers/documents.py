from __future__ import annotations

from datetime import date, datetime, timezone
import base64
import hashlib
import re
import time
from typing import Any
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response

from backend.config import MAX_UPLOAD_BYTES, local_data_directory
from backend.schemas.documents import (
    ApprovalRequest,
    AuthorizationRevocationRequest,
    CorrectionRequest,
    ProcessDocumentRequest,
    RejectRequest,
    ReviewPatchRequest,
    ValidationRequest,
)
from backend.schemas.approval_assistant import (
    ApprovalAnalysisRequest,
)
from backend.security import (
    audit,
    can_access_employee_document,
    get_current_user,
    permitted_employee_ids,
    verify_user_password,
)
from backend.services.approval_assistant import (
    ApprovalAnalysisInProgress,
    analyze_once,
    build_approval_analysis,
    cached_analysis,
)
from backend.services.processing import ProcessingService
from backend.services.processing import filtered_document_rows
from modules.database import (
    DuplicateDocumentError,
    DocumentNotFoundError,
    StaleRevisionError,
    approve_document,
    current_document_authorization,
    get_document_authorizations,
    get_correction_history,
    get_document,
    get_document_events,
    get_document_submission,
    find_business_duplicate,
    organization_external_ai_enabled,
    get_organization_seal,
    get_user_signature,
    reject_document,
    request_document_correction,
    revoke_document_authorization,
    record_ai_approval_decision_entry,
    record_document_event_entry,
    save_document_review,
)
from modules.excel_export import create_excel_workbook
from modules.pdf_reader import read_pdf_document, render_pdf_page
from modules.review_workflow import record_corrections
from modules.validator import validate_order
from modules.ai_engine import OLLAMA_MODEL, inspect_model_loaded
from modules.gemini_backup import configuration_status as gemini_configuration_status

router = APIRouter(
    prefix="/documents",
    tags=["documents"],
    dependencies=[Depends(get_current_user)],
)
processing_service = ProcessingService()


def _safe_pdf_name(filename: str | None) -> str:
    candidate = (filename or "purchase-order.pdf").replace("\x00", "")
    basename = candidate.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not basename or not basename.casefold().endswith(".pdf"):
        raise HTTPException(
            status_code=415,
            detail={"code": "unsupported_file_type", "message": "Upload a PDF file."},
        )
    sanitized = re.sub(r"[\x00-\x1f\x7f]", "", basename)
    return sanitized[:255] or "purchase-order.pdf"


def _review_dict(request: ReviewPatchRequest) -> dict:
    return request.reviewed_data.model_dump(mode="python")


def _organization_scope(user: dict) -> str | None:
    return (
        None
        if user["role"] in {"admin", "super_admin"}
        else user["organization_id"]
    )


def _actor_user_id(user: dict) -> str | None:
    user_id = user.get("user_id")
    return str(user_id) if user_id else None


def _data_url(image_data: bytes | None, mime_type: str | None) -> str | None:
    if not image_data or mime_type not in {"image/png", "image/jpeg"}:
        return None
    encoded = base64.b64encode(image_data).decode("ascii")
    return f"data:{mime_type};base64,{encoded}"


def _authorization_payload(document_id: str, organization_id: str) -> list[dict]:
    records = get_document_authorizations(
        document_id,
        organization_id=organization_id,
    )
    return [
        {
            key: value
            for key, value in {
                "authorization_id": record["authorization_id"],
                "revision_id": record["revision_id"],
                "authorization_method": record["authorization_method"],
                "status": record["status"],
                "authorized_by_name": record["authorized_by_name"],
                "authorized_by_employee_id": record["authorized_by_employee_id"],
                "authorized_by_role": record["authorized_by_role"],
                "authorized_at": record["authorized_at"],
                "revoked_at": record["revoked_at"],
                "revoked_by_name": record["revoked_by_name"],
                "revocation_reason": record["revocation_reason"],
                "signature_image": _data_url(
                    record["signature_data"],
                    record["signature_mime_type"],
                ),
                "company_seal_image": _data_url(
                    record["seal_data"],
                    record["seal_mime_type"],
                ),
            }.items()
        }
        for record in records
    ]


def _authorized_document(
    document_id: str,
    user: dict,
) -> tuple[dict | None, Any]:
    organization_id = _organization_scope(user)
    document = get_document(document_id, organization_id=organization_id)
    job = processing_service.get_job(document_id, organization_id)
    owner_user_id = (
        document.get("uploaded_by_user_id")
        if document is not None
        else getattr(job, "uploaded_by_user_id", None)
    )
    if not can_access_employee_document(user, owner_user_id):
        raise DocumentNotFoundError("The purchase order was not found.")
    if user["role"] in {"admin", "super_admin", "organization_admin"} and document is not None:
        audit(
            user,
            "access_document",
            "document",
            document_id,
            organization_id=str(document["organization_id"]),
        )
    if document is None and job is None:
        raise DocumentNotFoundError("The purchase order was not found.")
    return document, job


def _save_persisted_review(
    document_id: str,
    request: ReviewPatchRequest,
    organization_id: str | None,
    reviewer_user_id: str | None,
) -> dict:
    document = get_document(document_id, organization_id=organization_id)
    if document is None:
        raise DocumentNotFoundError("The purchase order was not found.")
    current_revision = document.get("current_revision") or {}
    revision_id = str(document.get("current_revision_id") or "")
    if not request.expected_revision_id:
        raise StaleRevisionError(
            "The active revision identifier is required before editing this purchase order."
        )
    if request.expected_revision_id != revision_id:
        raise StaleRevisionError(
            "This purchase order changed in another session. Reload it before editing."
        )
    previous = current_revision.get("reviewed_data") or {}
    updated = _review_dict(request)
    original = document.get("original_ai_extraction") or {}
    validation = validate_order(updated, document_hash=document.get("document_hash"))
    validation_summary = {
        "status": validation.status,
        "checks_passed": validation.checks_passed,
        "error_count": len(validation.errors),
        "warning_count": len(validation.warnings),
        "issues": [issue.__dict__ for issue in validation.issues],
    }
    correction_history = [
        {
            "field_name": item.get("field_name"),
            "original_value": item.get("original_value"),
            "corrected_value": item.get("corrected_value"),
            "line_number": item.get("line_index"),
            "timestamp": item.get("corrected_at"),
        }
        for item in document.get("corrections", [])
    ]
    corrections = record_corrections(
        original,
        previous,
        updated,
        correction_history,
        datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
    )
    save_document_review(
        document_id=document_id,
        expected_revision_id=revision_id,
        original_ai_extraction=original,
        reviewed_data=updated,
        validation_summary=validation_summary,
        corrections=corrections,
        organization_id=organization_id,
        reviewer_user_id=reviewer_user_id,
    )
    saved = get_document(document_id, organization_id=organization_id)
    if saved is None:
        raise DocumentNotFoundError("The purchase order could not be loaded after saving.")
    return saved


def _direct_status(document: dict) -> dict:
    status_map = {
        "Needs Review": ("ready_for_review", "Ready for review"),
        "Awaiting Approval": ("awaiting_approval", "Awaiting Approval"),
        "Correction Required": ("correction_required", "Correction Required"),
        "Approved": ("approved", "Approved"),
        "Rejected": ("rejected", "Rejected"),
    }
    status, stage = status_map.get(
        str(document.get("status")),
        ("uploaded", "Uploaded"),
    )
    if status == "ready_for_review" and document.get("reviewed_by_user_id"):
        status, stage = "awaiting_approval", "Awaiting Approval"
    if status == "approved" and document.get("authorization_status") == "Authorized":
        stage = "Excel Ready"
    return {
        "document_id": document["document_id"],
        "document_name": document["document_name"],
        "status": status,
        "stage": stage,
        "elapsed_seconds": None,
        "stage_timings": {
            key: value
            for key, value in {
                "pdf_reading_duration": document.get("pdf_reading_duration"),
                "ai_extraction_duration": document.get("ai_extraction_duration"),
                "review_elapsed_duration": document.get("review_elapsed_duration"),
                "total_workflow_duration": document.get("total_workflow_duration"),
            }.items()
            if value is not None
        },
        "error": None,
        "model": None,
        "document": document,
    }


@router.post("/upload", status_code=201)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    benchmark_run_id: str | None = Form(default=None),
    user_comment: str = Form(default="", max_length=1000),
    external_processing_authorized: bool = Form(default=False),
) -> dict:
    user = request.state.user
    if user["role"] not in {"client", "officer"} or not user["organization_id"]:
        raise HTTPException(
            status_code=403,
            detail={"code": "client_upload_required", "message": "A client organization is required to upload documents."},
        )
    organization_id = str(user["organization_id"])
    document_name = _safe_pdf_name(file.filename)
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    await file.close()
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "upload_too_large",
                "message": f"PDF files must not exceed {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
            },
        )
    if not content:
        raise HTTPException(
            status_code=422,
            detail={"code": "empty_file", "message": "The uploaded PDF is empty."},
        )
    started = time.perf_counter()
    try:
        pdf_info = await run_in_threadpool(read_pdf_document, content)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_pdf", "message": str(exc)},
        ) from exc
    pdf_reading_seconds = time.perf_counter() - started
    digest = hashlib.sha256(content).hexdigest()
    if external_processing_authorized:
        configuration = gemini_configuration_status()
        if (
            benchmark_run_id
            or not configuration["enabled"]
            or not configuration["configured"]
            or not organization_external_ai_enabled(organization_id)
        ):
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "external_processing_not_permitted",
                    "message": (
                        "Gemini backup requires an enabled backend configuration, "
                        "organization permission, and per-document authorization."
                    ),
                },
            )
    benchmark_model_loaded_before_run = None
    if benchmark_run_id:
        from modules.benchmark import get_benchmark_run, load_expected_extractions

        benchmark_run = get_benchmark_run(
            benchmark_run_id,
            organization_id=organization_id,
        )
        if (
            benchmark_run is None
            or benchmark_run.get("processing_method") != "ai_assisted"
            or benchmark_run.get("status") != "awaiting_upload"
        ):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "benchmark_not_ready",
                    "message": "The selected AI benchmark is not waiting for an upload.",
                },
            )
        if benchmark_run.get("sample_document_reference") != document_name:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "benchmark_sample_mismatch",
                    "message": "Upload the selected fictional benchmark sample.",
                },
            )
        if document_name not in load_expected_extractions():
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "unsupported_benchmark_sample",
                    "message": "The uploaded file is not a supported benchmark sample.",
                },
            )
        benchmark_model_loaded_before_run = inspect_model_loaded(OLLAMA_MODEL)
    try:
        job = processing_service.create_upload(
            organization_id=organization_id,
            document_name=document_name,
            document_hash=digest,
            uploaded_by_user_id=_actor_user_id(user),
            user_comment=user_comment,
            external_processing_authorized=external_processing_authorized,
            pdf_info=pdf_info,
            pdf_reading_seconds=pdf_reading_seconds,
            content=content,
            benchmark_run_id=benchmark_run_id,
            benchmark_model_loaded_before_run=benchmark_model_loaded_before_run,
        )
    except BufferError as exc:
        raise HTTPException(
            status_code=429,
            detail={"code": "processing_queue_full", "message": str(exc)},
        ) from exc
    except DuplicateDocumentError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "duplicate_document",
                "message": str(exc),
                "existing_document_id": exc.existing_document_id,
            },
        ) from exc
    audit(user, "upload_document", "document", job.document_id)
    job, processing_started = processing_service.start_processing(
        job.document_id,
        organization_id=organization_id,
        processed_by_user_id=_actor_user_id(user),
    )
    if processing_started:
        audit(user, "process_document", "document", job.document_id)
    return {
        "data": {
            "document_id": job.document_id,
            "document_name": job.document_name,
            "status": job.status,
            "stage": job.stage,
            "page_count": pdf_info.page_count,
            "file_size_bytes": pdf_info.file_size_bytes,
            "pdf_reading_duration": pdf_reading_seconds,
            "completed_stages": job.completed_stages,
            "processing_started": processing_started,
        }
    }


@router.post("/{document_id}/process", status_code=202)
def process_document(
    http_request: Request,
    document_id: str,
    request: ProcessDocumentRequest | None = None,
) -> dict:
    user = http_request.state.user
    organization_id = _organization_scope(user)
    if user["role"] not in {"client", "officer"}:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "document_processing_forbidden",
                "message": "Only Officers can process uploaded documents.",
            },
        )
    _authorized_document(document_id, user)
    try:
        job, started = processing_service.start_processing(
            document_id,
            organization_id=organization_id,
            processed_by_user_id=_actor_user_id(user),
            parent_document_id=(
                request.parent_document_id if request is not None else None
            ),
        )
    except KeyError as exc:
        if get_document(document_id, organization_id=organization_id) is not None:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "already_processed",
                    "message": "This document has already been processed.",
                },
            ) from exc
        raise DocumentNotFoundError("The uploaded document was not found.") from exc
    if started:
        audit(user, "process_document", "document", document_id)
    return {
        "data": {
            "document_id": document_id,
            "status": job.status,
            "stage": job.stage,
            "processing_started": started,
            "already_processing": job.status
            in {"queued", "reading_document", "extracting", "validating"},
            "already_processed": job.status
            in {
                "ready_for_review",
                "awaiting_approval",
                "correction_required",
                "approved",
                "rejected",
            },
        }
    }


@router.get("/{document_id}/status")
def document_status(request: Request, document_id: str) -> dict:
    user = request.state.user
    document, job = _authorized_document(document_id, user)
    if job is not None:
        return {"data": processing_service.status_payload(job)}
    if document is None:
        raise DocumentNotFoundError("The purchase order was not found.")
    return {"data": _direct_status(document)}


@router.get("/{document_id}/preview")
async def document_preview(
    request: Request,
    document_id: str,
    page: int = Query(default=1, ge=1),
) -> Response:
    user = request.state.user
    try:
        canonical_id = str(uuid.UUID(document_id))
    except ValueError as exc:
        raise DocumentNotFoundError("The purchase order was not found.") from exc
    document, job = _authorized_document(canonical_id, user)
    upload_path = (
        local_data_directory() / "uploads" / f"{canonical_id}.pdf"
    ).resolve()
    upload_directory = (local_data_directory() / "uploads").resolve()
    if upload_path.parent != upload_directory or not upload_path.is_file():
        raise DocumentNotFoundError("The original PDF preview is not available.")
    content = await run_in_threadpool(upload_path.read_bytes)
    try:
        info = job.pdf_info if job is not None else await run_in_threadpool(
            read_pdf_document, content
        )
        image = await run_in_threadpool(render_pdf_page, content, page)
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_page", "message": str(exc)},
        ) from exc
    return Response(
        content=image,
        media_type="image/png",
        headers={"X-Page-Count": str(info.page_count)},
    )


@router.get("/{document_id}")
def get_document_details(request: Request, document_id: str) -> dict:
    user = request.state.user
    document, job = _authorized_document(document_id, user)
    if job is not None and job.status == "failed":
        submission = get_document_submission(
            document_id,
            organization_id=_organization_scope(user),
        )
        return {
            "data": {
                **processing_service.status_payload(job),
                "submission": submission,
                "user_comment": submission["user_comment"] if submission else job.user_comment,
            }
        }
    if document is not None:
        document_payload = {
            **document,
            "authorization_history": _authorization_payload(
                document_id,
                str(document["organization_id"]),
            ),
        }
        if document.get("status") == "Rejected":
            rejection_event = next(
                (
                    event
                    for event in get_document_events(
                        organization_id=str(document["organization_id"]),
                        document_id=document_id,
                        limit=500,
                    )
                    if event.get("event_type") == "rejected"
                ),
                None,
            )
            reason = (rejection_event or {}).get("details", {}).get("reason")
            document_payload["rejection_reason"] = (
                reason if isinstance(reason, str) and reason.strip() else None
            )
        return {
            "data": document_payload
        }
    if job is not None:
        return {"data": processing_service.status_payload(job)}
    raise DocumentNotFoundError("The purchase order was not found.")


@router.get("/{document_id}/authorization")
def document_authorization_context(request: Request, document_id: str) -> dict:
    user = request.state.user
    document, job = _authorized_document(document_id, user)
    if document is None:
        raise DocumentNotFoundError("Process the purchase order before authorizing it.")
    organization_id = str(document["organization_id"])
    signature = get_user_signature(str(user["user_id"]))
    seal = get_organization_seal(organization_id)
    authorization = current_document_authorization(
        document_id,
        organization_id=organization_id,
    )
    return {
        "data": {
            "purchase_order_number": document.get("purchase_order_number"),
            "organization_id": organization_id,
            "organization_name": document.get("organization_name"),
            "organization_code": document.get("organization_code"),
            "uploaded_by_name": document.get("uploaded_by_name"),
            "uploaded_by_employee_id": document.get("uploaded_by_employee_id"),
            "uploaded_by_role": document.get("uploaded_by_role"),
            "user_comment": document.get("user_comment") or "",
            "submitted_at": document.get("uploaded_at"),
            "authorization_status": document.get("authorization_status"),
            "current_signature": _data_url(
                signature.get("image_data") if signature else None,
                signature.get("mime_type") if signature else None,
            ),
            "company_seal": _data_url(
                seal.get("image_data") if seal else None,
                seal.get("mime_type") if seal else None,
            ),
            "authorization": (
                {
                    "authorization_id": authorization["authorization_id"],
                    "status": authorization["status"],
                    "revision_id": authorization["revision_id"],
                    "authorization_method": authorization["authorization_method"],
                    "authorized_by_name": authorization["authorized_by_name"],
                    "authorized_at": authorization["authorized_at"],
                }
                if authorization
                else None
            ),
        }
    }


@router.patch("/{document_id}/review")
def review_document(
    http_request: Request,
    document_id: str,
    request: ReviewPatchRequest,
) -> dict:
    user = http_request.state.user
    organization_id = _organization_scope(user)
    if user["role"] not in {"client", "officer", "manager", "admin", "super_admin"}:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "document_review_forbidden",
                "message": "Your role cannot edit purchase orders.",
            },
        )
    document, job = _authorized_document(document_id, user)
    if job is not None:
        if request.expected_revision_id and request.expected_revision_id != job.revision_id:
            raise StaleRevisionError(
                "This purchase order changed in another session. Reload it before editing."
            )
        if request.parent_document_id and job.duplicate_candidate:
            if request.parent_document_id != job.duplicate_candidate.get("document_id"):
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "invalid_source_document",
                        "message": "The selected source purchase order does not match.",
                    },
                )
        saved = processing_service.save_review(
            document_id,
            request.reviewed_data,
            parent_document_id=request.parent_document_id,
            expected_revision_id=request.expected_revision_id,
            reviewer_user_id=_actor_user_id(user),
        )
    else:
        saved = _save_persisted_review(
            document_id, request, organization_id, _actor_user_id(user)
        )
    if saved.get("status") == "Awaiting Approval":
        processing_service.update_job_state(
            document_id,
            "awaiting_approval",
            "Awaiting Approval",
            organization_id,
        )
    elif saved.get("status") == "Correction Required":
        processing_service.update_job_state(
            document_id,
            "correction_required",
            "Correction Required",
            organization_id,
        )
    audit(user, "review_document", "document", document_id)
    return {"data": saved}


@router.post("/{document_id}/validate")
def validate_document(
    http_request: Request,
    document_id: str,
    request: ValidationRequest | None = None,
) -> dict:
    user = http_request.state.user
    organization_id = _organization_scope(user)
    if user["role"] == "organization_admin":
        raise HTTPException(
            status_code=403,
            detail={
                "code": "document_review_forbidden",
                "message": "Organization Admins have monitoring access only.",
            },
        )
    document, job = _authorized_document(document_id, user)
    if document is None:
        reviewed = (
            request.reviewed_data.model_dump(mode="python")
            if request and request.reviewed_data
            else job.reviewed_data or job.extraction_data or {}
        )
        validation = validate_order(
            reviewed,
            document_hash=job.document_hash,
        )
        summary = {
            "status": validation.status,
            "checks_passed": validation.checks_passed,
            "error_count": len(validation.errors),
            "warning_count": len(validation.warnings),
            "issues": [issue.__dict__ for issue in validation.issues],
        }
        job.validation = summary
        return {"data": summary}

    reviewed = (
        request.reviewed_data.model_dump(mode="python")
        if request and request.reviewed_data
        else document.get("current_revision", {}).get("reviewed_data", {})
    )
    validation = validate_order(
        reviewed,
        document_hash=document.get("document_hash"),
    )
    summary = {
        "status": validation.status,
        "checks_passed": validation.checks_passed,
        "error_count": len(validation.errors),
        "warning_count": len(validation.warnings),
        "issues": [issue.__dict__ for issue in validation.issues],
    }
    current_revision_id = str(document["current_revision_id"])
    if request and request.reviewed_data:
        if request.expected_revision_id != current_revision_id:
            raise StaleRevisionError(
                "This purchase order changed in another session. Reload it before validating."
            )
        return {
            "data": _save_persisted_review(
                document_id,
                ReviewPatchRequest(
                    expected_revision_id=request.expected_revision_id,
                    reviewed_data=request.reviewed_data,
                ),
                organization_id,
                _actor_user_id(user),
            )["current_revision"]["validation_summary"]
        }
    save_document_review(
        document_id=document_id,
        expected_revision_id=current_revision_id,
        original_ai_extraction=document.get("original_ai_extraction") or {},
        reviewed_data=reviewed,
        validation_summary=summary,
        organization_id=organization_id,
        reviewer_user_id=_actor_user_id(user),
    )
    return {"data": summary}


@router.post("/{document_id}/approval-analysis")
async def analyze_for_approval(
    request_context: Request,
    document_id: str,
    request: ApprovalAnalysisRequest,
) -> dict:
    user = request_context.state.user
    if user["role"] not in {
        "manager",
        "organization_admin",
        "admin",
        "super_admin",
    }:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "approval_analysis_forbidden",
                "message": "Your role cannot request Manager approval analysis.",
            },
        )

    document, job = _authorized_document(document_id, user)
    if document is None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "document_not_ready",
                "message": "Complete document processing before requesting approval analysis.",
            },
        )
    revision_id = str(document.get("current_revision_id") or "")
    if not revision_id:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "document_not_ready",
                "message": "Save a human review before requesting approval analysis.",
            },
        )
    if request.expected_revision_id != revision_id:
        raise StaleRevisionError(
            "This purchase order changed in another session. Reload it before analysis."
        )

    organization_id = str(document["organization_id"])
    cached = cached_analysis(organization_id, document_id, revision_id)
    if cached is not None:
        audit(user, "analyze_document_for_approval", "document", document_id)
        return {
            "data": cached.model_copy(update={"cache_hit": True}).model_dump(
                mode="json"
            )
        }

    try:
        canonical_id = str(uuid.UUID(document_id))
    except ValueError as exc:
        raise DocumentNotFoundError("The purchase order was not found.") from exc
    uploads_directory = (local_data_directory() / "uploads").resolve()
    upload_path = (uploads_directory / f"{canonical_id}.pdf").resolve()
    if upload_path.parent != uploads_directory or not upload_path.is_file():
        raise DocumentNotFoundError("The original PDF is not available for analysis.")

    pdf_info = job.pdf_info if job is not None else None
    if pdf_info is None:
        content = await run_in_threadpool(upload_path.read_bytes)
        try:
            pdf_info = await run_in_threadpool(read_pdf_document, content)
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={"code": "source_unreadable", "message": str(exc)},
            ) from exc

    revision = document.get("current_revision") or {}
    reviewed = revision.get("reviewed_data") or {}
    submission = get_document_submission(
        document_id,
        organization_id=organization_id,
    )
    allow_external_fallback = bool(
        organization_external_ai_enabled(organization_id)
        and submission
        and submission.get("external_processing_authorized")
    )
    duplicate = None
    po_number = reviewed.get("purchase_order_number")
    buyer_name = reviewed.get("buyer_customer_name")
    if po_number and buyer_name:
        duplicate = find_business_duplicate(
            str(po_number),
            str(buyer_name),
            exclude_document_id=document_id,
            organization_id=organization_id,
        )

    try:
        analysis, cache_hit = await run_in_threadpool(
            analyze_once,
            organization_id,
            document_id,
            revision_id,
            lambda: build_approval_analysis(
                document=document,
                page_texts=pdf_info.page_texts,
                employee_comment=str((submission or {}).get("user_comment") or ""),
                duplicate_document=duplicate,
                allow_external_fallback=allow_external_fallback,
            ),
        )
    except ApprovalAnalysisInProgress as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "analysis_in_progress",
                "message": str(exc),
            },
        ) from exc

    latest = get_document(document_id, organization_id=organization_id)
    if latest is None or latest.get("current_revision_id") != revision_id:
        raise StaleRevisionError(
            "The purchase order changed during analysis. Reload before acting on the result."
        )
    response_analysis = analysis.model_copy(update={"cache_hit": cache_hit})
    if not cache_hit:
        actor_id = _actor_user_id(user)
        if actor_id is None:
            raise HTTPException(
                status_code=401,
                detail={
                    "code": "authentication_required",
                    "message": "Sign in again before recording the analysis.",
                },
            )
        record_document_event_entry(
            document_id=document_id,
            organization_id=organization_id,
            user_id=actor_id,
            event_type="ai_approval_analysis",
            details=response_analysis.model_dump(mode="json"),
        )
    audit(user, "analyze_document_for_approval", "document", document_id)
    return {"data": response_analysis.model_dump(mode="json")}


@router.post("/{document_id}/approve")
def approve(
    request_context: Request,
    document_id: str,
    request: ApprovalRequest,
) -> dict:
    user = request_context.state.user
    organization_id = _organization_scope(user)
    if user["role"] not in {
        "manager",
        "organization_admin",
        "admin",
        "super_admin",
    }:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "approval_role_required",
                "message": "Your role cannot approve documents.",
            },
        )
    document, _ = _authorized_document(document_id, user)
    if document is None:
        raise DocumentNotFoundError("The purchase order was not found.")
    if request.expected_revision_id != document.get("current_revision_id"):
        raise StaleRevisionError(
            "This purchase order changed in another session. Reload it before approving."
        )
    actor_id = _actor_user_id(user)
    if actor_id is None or not verify_user_password(actor_id, request.password):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "password_reconfirmation_failed",
                "message": "Password confirmation failed. Enter your current password to authorize.",
            },
        )
    revision = document.get("current_revision") or {}
    reviewed_data = revision.get("reviewed_data") or {}
    validation = validate_order(
        reviewed_data,
        document_hash=document.get("document_hash"),
    )
    validation_summary = {
        "status": validation.status,
        "checks_passed": validation.checks_passed,
        "error_count": len(validation.errors),
        "warning_count": len(validation.warnings),
        "issues": [issue.__dict__ for issue in validation.issues],
    }
    if validation.status == "blocked":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "financial_validation_required",
                "message": "Resolve financial validation errors before authorization.",
            },
        )
    organization_id = str(document["organization_id"])
    signature = get_user_signature(actor_id)
    seal = get_organization_seal(organization_id)
    approval_started = time.perf_counter()
    approved = approve_document(
        document_id=document_id,
        revision_id=request.expected_revision_id,
        employee_name=str(user["full_name"]),
        validation_summary=validation_summary,
        employee_confirmed=request.employee_confirmed,
        warnings_acknowledged=request.warnings_acknowledged,
        organization_id=organization_id,
        approved_by_user_id=actor_id,
        authorization={
            "method": request.authorization_method,
            "signature_consent": request.signature_consent,
            "signature_data": signature.get("image_data") if signature else None,
            "signature_mime_type": signature.get("mime_type") if signature else None,
            "seal_data": seal.get("image_data") if seal else None,
            "seal_mime_type": seal.get("mime_type") if seal else None,
            "authorized_by_user_id": actor_id,
            "authorized_by_name": str(user["full_name"]),
            "authorized_by_employee_id": user.get("employee_id"),
            "authorized_by_role": str(user["role"]),
        },
    )
    record_ai_approval_decision_entry(
        document_id=document_id,
        revision_id=request.expected_revision_id,
        organization_id=organization_id,
        user_id=actor_id,
        final_decision="approved",
    )
    create_excel_workbook(
        document_id,
        organization_id=organization_id,
    )
    processing_service.update_job_state(
        document_id, "approved", "Excel Ready", organization_id
    )
    job = processing_service.get_job(document_id, organization_id)
    if job is not None and job.benchmark_run_id:
        from modules.benchmark import update_benchmark_run

        update_benchmark_run(
            job.benchmark_run_id,
            {
                "approval_duration_seconds": time.perf_counter() - approval_started,
                "approval_timestamp": approved.get("approval_timestamp"),
            },
            organization_id=organization_id,
        )
    audit(user, "authorize_and_approve_document", "document", document_id)
    return {
        "data": {
            **approved,
            "authorization_history": _authorization_payload(
                document_id,
                organization_id,
            ),
        }
    }


@router.post("/{document_id}/authorization/revoke")
def revoke_authorization(
    request_context: Request,
    document_id: str,
    request: AuthorizationRevocationRequest,
) -> dict:
    user = request_context.state.user
    if user["role"] not in {"client", "manager", "admin", "super_admin"}:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "authorization_role_required",
                "message": "Your role cannot revoke document authorization.",
            },
        )
    organization_scope = _organization_scope(user)
    document, _ = _authorized_document(document_id, user)
    if document is None:
        raise DocumentNotFoundError("The purchase order was not found.")
    if request.expected_revision_id != document.get("current_revision_id"):
        raise StaleRevisionError("Reload the current revision before revoking authorization.")
    actor_id = _actor_user_id(user)
    if actor_id is None:
        raise HTTPException(status_code=401, detail="Sign in to continue.")
    revoked = revoke_document_authorization(
        document_id=document_id,
        revision_id=request.expected_revision_id,
        revoked_by_user_id=actor_id,
        reason=request.reason,
        organization_id=organization_scope,
    )
    processing_service.update_job_state(
        document_id,
        "ready_for_review",
        "Authorization revoked",
        organization_scope,
    )
    audit(user, "revoke_document_authorization", "document", document_id)
    return {
        "data": {
            **revoked,
            "authorization_history": _authorization_payload(
                document_id,
                str(document["organization_id"]),
            ),
        }
    }


@router.post("/{document_id}/reject")
def reject(
    request_context: Request,
    document_id: str,
    request: RejectRequest,
) -> dict:
    user = request_context.state.user
    organization_id = _organization_scope(user)
    if user["role"] not in {"client", "manager", "admin", "super_admin"}:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "approval_role_required",
                "message": "Your role cannot reject documents.",
            },
        )
    document, _ = _authorized_document(document_id, user)
    if document is None:
        raise DocumentNotFoundError("The purchase order was not found.")
    if request.expected_revision_id != document.get("current_revision_id"):
        raise StaleRevisionError(
            "This purchase order changed in another session. Reload it before rejecting."
        )
    rejected = reject_document(
        document_id=document_id,
        revision_id=request.expected_revision_id,
        employee_name=str(user["full_name"]),
        reason=request.reason,
        organization_id=organization_id,
        reviewed_by_user_id=_actor_user_id(user),
    )
    actor_id = _actor_user_id(user)
    if actor_id is not None:
        record_ai_approval_decision_entry(
            document_id=document_id,
            revision_id=request.expected_revision_id,
            organization_id=str(document["organization_id"]),
            user_id=actor_id,
            final_decision="rejected",
            manager_feedback_note=request.reason,
        )
    processing_service.update_job_state(
        document_id, "rejected", "Rejected", organization_id
    )
    audit(user, "reject_document", "document", document_id)
    return {"data": rejected}


@router.post("/{document_id}/request-correction")
def request_correction(
    request_context: Request,
    document_id: str,
    request: CorrectionRequest,
) -> dict:
    user = request_context.state.user
    organization_id = _organization_scope(user)
    if user["role"] not in {"client", "manager", "admin", "super_admin"}:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "approval_role_required",
                "message": "Your role cannot request document corrections.",
            },
        )
    document, _ = _authorized_document(document_id, user)
    if document is None:
        raise DocumentNotFoundError("The purchase order was not found.")
    if request.expected_revision_id != document.get("current_revision_id"):
        raise StaleRevisionError(
            "This purchase order changed in another session. Reload it before requesting a correction."
        )
    requester_id = _actor_user_id(user)
    if requester_id is None:
        raise HTTPException(
            status_code=401,
            detail={"code": "authentication_required", "message": "Sign in to request a correction."},
        )
    requested = request_document_correction(
        document_id=document_id,
        revision_id=request.expected_revision_id,
        reason=request.reason,
        requested_by_user_id=requester_id,
        organization_id=organization_id,
    )
    record_ai_approval_decision_entry(
        document_id=document_id,
        revision_id=request.expected_revision_id,
        organization_id=str(document["organization_id"]),
        user_id=requester_id,
        final_decision="correction_requested",
        manager_feedback_note=request.reason,
    )
    processing_service.update_job_state(
        document_id,
        "correction_required",
        "Correction Required",
        organization_id,
    )
    audit(user, "request_document_correction", "document", document_id)
    return {"data": requested}


@router.get("/{document_id}/export")
def export_document(
    request: Request,
    document_id: str,
    include_comment: bool = Query(default=False),
) -> Response:
    user = request.state.user
    organization_id = _organization_scope(user)
    document, _ = _authorized_document(document_id, user)
    if document is None:
        raise DocumentNotFoundError("The purchase order was not found.")
    export_started = time.perf_counter()
    workbook = create_excel_workbook(
        document_id,
        organization_id=organization_id,
        exported_by_user_id=_actor_user_id(user),
        include_comment=include_comment,
    )
    export_duration = time.perf_counter() - export_started
    _complete_benchmark_export(document_id, export_duration, organization_id)
    audit(user, "export_document", "document", document_id)
    return Response(
        content=workbook,
        media_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        headers={
            "Content-Disposition": (
                f'attachment; filename="purchase-order-{document_id}.xlsx"'
            )
        },
    )


def _complete_benchmark_export(
    document_id: str,
    export_duration: float,
    organization_id: str | None,
) -> None:
    from modules.benchmark import (
        complete_ai_run,
        get_benchmark_run,
        list_benchmark_runs,
        update_benchmark_run,
    )

    job = processing_service.get_job(document_id, organization_id)
    run_id = job.benchmark_run_id if job else None
    if run_id is None:
        for run in list_benchmark_runs(organization_id=organization_id):
            metrics = run.get("ollama_metrics")
            if isinstance(metrics, dict) and metrics.get("api_document_id") == document_id:
                run_id = str(run["run_id"])
                break
    if run_id is None:
        return
    run = get_benchmark_run(run_id, organization_id=organization_id)
    if run is None or run.get("status") != "review_required":
        return
    approval_duration = run.get("approval_duration_seconds")
    approval_timestamp = run.get("approval_timestamp")
    if approval_duration is None or not approval_timestamp:
        return
    update_benchmark_run(
        run_id,
        {"excel_generation_duration_seconds": export_duration},
        organization_id=organization_id,
    )
    complete_ai_run(
        run_id,
        approval_timestamp=str(approval_timestamp),
        approval_duration_seconds=float(approval_duration),
        excel_generation_duration_seconds=export_duration,
    )


@router.get("")
def list_document_history(
    request: Request,
    organization_id_filter: str | None = Query(default=None, alias="organization_id"),
    search: str | None = None,
    status: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    sort_by: str = Query(
        default="processed_at",
        pattern="^(processed_at|purchase_order_number|customer|supplier_name|status)$",
    ),
    order: str = Query(default="desc", pattern="^(asc|desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
) -> dict:
    user = request.state.user
    organization_id = _organization_scope(user)
    if user["role"] in {"admin", "super_admin"}:
        organization_id = organization_id_filter
        audit(
            user,
            "view_all_documents",
            "document",
            None,
            organization_id=organization_id,
        )
    elif organization_id_filter is not None:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "organization_filter_forbidden",
                "message": "Client accounts cannot select another organization.",
            },
        )
    if date_from:
        date.fromisoformat(date_from)
    if date_to:
        date.fromisoformat(date_to)
    if date_from and date_to and date_from > date_to:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_date_range",
                "message": "The start date must not be after the end date.",
            },
        )
    return {
        "data": filtered_document_rows(
            search=search,
            status=status,
            date_from=date_from,
            date_to=date_to,
            sort_by=sort_by,
            order=order,
            page=page,
            page_size=page_size,
            organization_id=organization_id,
            user_ids=permitted_employee_ids(user),
        )
    }


@router.get("/{document_id}/corrections")
def document_corrections(request: Request, document_id: str) -> dict:
    user = request.state.user
    organization_id = _organization_scope(user)
    _authorized_document(document_id, user)
    return {
        "data": get_correction_history(
            document_id,
            organization_id=organization_id,
        )
    }
