from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import re
from threading import Lock
import time
from typing import Any, Callable, Mapping, Sequence

from backend.config import MIN_INFERENCE_MEMORY_BYTES
from backend.services.system_status import available_memory_bytes
from backend.schemas.approval_assistant import (
    ApprovalAnalysis,
    ApprovalFinding,
    ApprovalSourceEvidence,
)
from modules.ai_engine import (
    MAX_DOCUMENT_TEXT_CHARS,
    OllamaError,
    PurchaseOrder,
    extract_purchase_order,
)
from modules.local_parser import parse_purchase_order_text
from modules.review_workflow import purchase_order_for_review
from modules.validator import ValidationIssue, validate_order

_REQUIRED_SOURCE_FIELDS = (
    "purchase_order_number",
    "purchase_order_date",
    "buyer_customer_name",
    "supplier_name",
    "currency",
    "grand_total",
)
_ANALYSIS_CACHE_LIMIT = 32
_analysis_guard = Lock()
_analysis_cache: OrderedDict[tuple[str, str, str], ApprovalAnalysis] = OrderedDict()
_active_analyses: set[tuple[str, str, str]] = set()


class ApprovalAnalysisInProgress(RuntimeError):
    pass


def cached_analysis(
    organization_id: str,
    document_id: str,
    revision_id: str,
) -> ApprovalAnalysis | None:
    key = (organization_id, document_id, revision_id)
    with _analysis_guard:
        analysis = _analysis_cache.get(key)
        if analysis is not None:
            _analysis_cache.move_to_end(key)
            return analysis.model_copy(deep=True)
    return None


def analyze_once(
    organization_id: str,
    document_id: str,
    revision_id: str,
    factory: Callable[[], ApprovalAnalysis],
) -> tuple[ApprovalAnalysis, bool]:
    key = (organization_id, document_id, revision_id)
    with _analysis_guard:
        cached = _analysis_cache.get(key)
        if cached is not None:
            _analysis_cache.move_to_end(key)
            return cached.model_copy(deep=True), True
        if key in _active_analyses:
            raise ApprovalAnalysisInProgress(
                "AI analysis is already running for this document revision."
            )
        _active_analyses.add(key)

    try:
        analysis = factory()
    except Exception:
        with _analysis_guard:
            _active_analyses.discard(key)
        raise

    with _analysis_guard:
        _active_analyses.discard(key)
        _analysis_cache[key] = analysis.model_copy(deep=True)
        _analysis_cache.move_to_end(key)
        while len(_analysis_cache) > _ANALYSIS_CACHE_LIMIT:
            _analysis_cache.popitem(last=False)
    return analysis, False


def clear_analysis_cache() -> None:
    with _analysis_guard:
        _analysis_cache.clear()
        _active_analyses.clear()


def _review_values(value: object) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        return {}
    data = dict(value)
    items = data.get("line_items")
    if isinstance(items, list):
        data["line_items"] = [
            {
                "item_number": item.get("item_number"),
                "product_description": item.get(
                    "product_description", item.get("product_name")
                ),
                "quantity": item.get("quantity"),
                "unit_of_measurement": item.get(
                    "unit_of_measurement", item.get("unit_of_measure")
                ),
                "unit_price": item.get("unit_price"),
                "line_amount": item.get("line_amount"),
            }
            for item in items
            if isinstance(item, Mapping)
        ]
    return data


def _purchase_order_from_text(text: str) -> PurchaseOrder:
    fields = parse_purchase_order_text(text)
    return PurchaseOrder.model_validate(
        {
            "purchase_order_number": fields.get("purchase_order_number"),
            "purchase_order_date": fields.get("purchase_order_date"),
            "buyer_customer_name": fields.get("buyer_customer_name"),
            "supplier_name": fields.get("supplier_name"),
            "currency": fields.get("currency"),
            "delivery_date": fields.get("delivery_date"),
            "delivery_address": fields.get("delivery_address"),
            "payment_terms": fields.get("payment_terms"),
            "line_items": fields.get("line_items"),
            "subtotal": fields.get("subtotal"),
            "discount": fields.get("discount"),
            "tax": fields.get("tax"),
            "shipping_charges": fields.get("shipping_charges"),
            "grand_total": fields.get("grand_total"),
        }
    )


def _needs_ai_candidates(purchase_order: PurchaseOrder) -> bool:
    data = purchase_order.model_dump(mode="python")
    if any(data.get(field_name) is None for field_name in _REQUIRED_SOURCE_FIELDS):
        return True
    line_items = purchase_order.line_items or []
    return not line_items or any(
        item.product_name is None
        or item.quantity is None
        or item.unit_price is None
        or item.line_amount is None
        for item in line_items
    )


def _normalized_text(value: object) -> str:
    if value is None:
        return ""
    return " ".join(str(value).casefold().split())


def _values_equal(left: object, right: object) -> bool:
    if left is None or right is None:
        return left is right
    try:
        left_decimal = Decimal(str(left).replace(",", "").strip())
        right_decimal = Decimal(str(right).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return _normalized_text(left) == _normalized_text(right)
    if left_decimal.is_finite() and right_decimal.is_finite():
        return left_decimal.normalize() == right_decimal.normalize()
    return _normalized_text(left) == _normalized_text(right)


def _value_candidates(value: object) -> tuple[str, ...]:
    raw = str(value).strip()
    candidates = [raw]
    try:
        decimal = Decimal(raw.replace(",", ""))
    except (InvalidOperation, ValueError):
        return tuple(candidates)
    if not decimal.is_finite():
        return tuple(candidates)
    candidates.append(format(decimal, "f"))
    candidates.append(f"{decimal:,.2f}")
    if decimal == decimal.to_integral_value():
        candidates.append(f"{decimal:,.0f}")
    return tuple(dict.fromkeys(candidate for candidate in candidates if candidate))


def _find_evidence(
    field_name: str,
    value: object,
    pages: Sequence[str],
) -> ApprovalSourceEvidence | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    candidates = _value_candidates(value)
    normalized_candidates = tuple(_normalized_text(item) for item in candidates)
    numeric_candidates = tuple(
        re.sub(r"[,\s]", "", item)
        for item in candidates
        if re.fullmatch(r"[+-]?[\d,\s]+(?:\.\d+)?", item)
    )

    for page_number, page in enumerate(pages, start=1):
        normalized_page = _normalized_text(page)
        matched = any(
            candidate and candidate in normalized_page
            for candidate in normalized_candidates
        )
        if not matched and numeric_candidates:
            compact_page = re.sub(r"[,\s]", "", page)
            matched = any(
                re.search(
                    rf"(?<![\d.]){re.escape(candidate)}(?![\d.])",
                    compact_page,
                    re.IGNORECASE,
                )
                for candidate in numeric_candidates
            )
        if not matched:
            continue

        excerpt = next(
            (
                line.strip()[:240]
                for line in page.splitlines()
                if any(
                    candidate and candidate in _normalized_text(line)
                    for candidate in normalized_candidates
                )
            ),
            page.strip()[:240] or None,
        )
        return ApprovalSourceEvidence(
            field_name=field_name,
            value=str(value),
            page_number=page_number,
            excerpt=excerpt,
        )
    return None


def _unsupported_document(pages: Sequence[str]) -> bool:
    if not pages:
        return False
    first_page = "\n".join(pages[0].splitlines()[:12]).casefold()
    has_purchase_order_marker = bool(
        re.search(r"\b(?:purchase\s+order|purchase\s+order\s+no\.?|p\.?\s*o\.?\s*(?:no\.?|#))\b", first_page)
    )
    has_other_document_title = bool(
        re.search(r"^\s*(?:tax\s+)?invoice\b|^\s*(?:packing\s+slip|delivery\s+receipt)\b", first_page)
    )
    return has_other_document_title and not has_purchase_order_marker


def _source_extraction(
    text: str,
    *,
    allow_external_fallback: bool,
) -> tuple[PurchaseOrder | None, PurchaseOrder | None, str]:
    if not text.strip():
        return None, None, "deterministic_no_text"

    if len(text) > MAX_DOCUMENT_TEXT_CHARS:
        return (
            _purchase_order_from_text(text[:MAX_DOCUMENT_TEXT_CHARS]),
            None,
            "deterministic_text_limit",
        )
    deterministic = _purchase_order_from_text(text)
    if not _needs_ai_candidates(deterministic):
        return deterministic, None, "deterministic"
    available_memory = available_memory_bytes()
    if available_memory is None or available_memory < MIN_INFERENCE_MEMORY_BYTES:
        return deterministic, None, "deterministic_low_memory"

    try:
        extraction = extract_purchase_order(
            text,
            timeout=12.0,
            allow_external_fallback=allow_external_fallback,
        )
    except OllamaError:
        return deterministic, None, "deterministic_fallback"
    if extraction.provider == "deterministic":
        return deterministic, None, "deterministic"
    return deterministic, extraction.purchase_order, f"deterministic+{extraction.provider}"


def _ai_candidate_values(
    candidate: PurchaseOrder | None,
) -> dict[str, Any]:
    if candidate is None:
        return {}
    return purchase_order_for_review(candidate)


def _add_ai_candidate_findings(
    *,
    deterministic_values: Mapping[str, Any],
    candidate_values: Mapping[str, Any],
    warnings: list[ApprovalFinding],
) -> None:
    for field_name in _REQUIRED_SOURCE_FIELDS:
        candidate = candidate_values.get(field_name)
        if candidate is None or not str(candidate).strip():
            continue
        source = deterministic_values.get(field_name)
        if source is None or not str(source).strip():
            warnings.append(
                ApprovalFinding(
                    code="ai_candidate_unverified",
                    severity="info",
                    field_name=field_name,
                    message=(
                        "AI suggested a value, but deterministic source parsing could not "
                        "verify its meaning. This suggestion is not evidence."
                    ),
                    submitted_value=candidate,
                    expected_value=None,
                    recommended_correction="Compare the value directly with the labeled source field before relying on it.",
                )
            )
        elif not _values_equal(source, candidate):
            warnings.append(
                ApprovalFinding(
                    code="ai_candidate_conflicts_with_source_parser",
                    severity="warning",
                    field_name=field_name,
                    message=(
                        "Local AI suggested a different value from the deterministic source parser. "
                        "The source excerpt and a human review must resolve the discrepancy."
                    ),
                    submitted_value=candidate,
                    expected_value=source,
                    recommended_correction="Do not apply the AI suggestion automatically; inspect the original labeled field.",
                )
            )


def _finding_from_validation(issue: ValidationIssue) -> ApprovalFinding:
    return ApprovalFinding(
        code=f"validation_{issue.field_name}",
        severity="blocking" if issue.severity == "error" else "warning",
        field_name=issue.field_name,
        line_number=issue.line_number,
        message=issue.explanation,
        submitted_value=issue.extracted_value,
        expected_value=issue.expected_value,
        recommended_correction=issue.suggested_action,
    )


def _analyze_fields(
    submitted: Mapping[str, Any],
    parsed_source: Mapping[str, Any],
    original_extraction: Mapping[str, Any],
    pages: Sequence[str],
) -> tuple[
    list[str],
    list[str],
    list[ApprovalFinding],
    list[ApprovalFinding],
    dict[str, Any],
    list[ApprovalSourceEvidence],
]:
    verified: list[str] = []
    unverified: list[str] = []
    blocking: list[ApprovalFinding] = []
    warnings: list[ApprovalFinding] = []
    expected_values: dict[str, Any] = {}
    evidence: list[ApprovalSourceEvidence] = []

    def compare(field_name: str, *, required: bool) -> None:
        submitted_value = submitted.get(field_name)
        source_value = parsed_source.get(field_name)
        original_value = original_extraction.get(field_name)
        source_evidence = _find_evidence(field_name, source_value, pages)
        is_missing = submitted_value is None or (
            isinstance(submitted_value, str) and not submitted_value.strip()
        )

        if source_value is not None and source_evidence is not None:
            evidence.append(source_evidence)
            expected_values[field_name] = source_value
            if is_missing:
                issue = ApprovalFinding(
                    code="source_value_missing_from_submission",
                    severity="blocking" if required else "warning",
                    field_name=field_name,
                    line_number=None,
                    message="The source document contains this value, but it is missing from the submitted review.",
                    original_value=original_value,
                    submitted_value=None,
                    expected_value=source_value,
                    evidence=[source_evidence],
                    recommended_correction="Enter the value exactly as shown in the source, then save and revalidate.",
                )
                (blocking if required else warnings).append(issue)
            elif not _values_equal(source_value, submitted_value):
                blocking.append(
                    ApprovalFinding(
                        code="source_submission_mismatch",
                        severity="blocking",
                        field_name=field_name,
                        message="The submitted value conflicts with the independently extracted source value.",
                        original_value=original_value,
                        submitted_value=submitted_value,
                        expected_value=source_value,
                        evidence=[source_evidence],
                        recommended_correction="Compare the source excerpt and correct the field only if the printed document supports that value.",
                    )
                )
            else:
                verified.append(field_name)
                if original_value is not None and not _values_equal(
                    original_value, submitted_value
                ):
                    warnings.append(
                        ApprovalFinding(
                            code="employee_correction_source_verified",
                            severity="info",
                            field_name=field_name,
                            message="The submitted correction matches the independently parsed source value.",
                            original_value=original_value,
                            submitted_value=submitted_value,
                            expected_value=submitted_value,
                            evidence=[source_evidence],
                        )
                    )
            return

        if is_missing and not required:
            return
        unverified.append(field_name)
        blocking.append(
            ApprovalFinding(
                code="source_value_unverified",
                severity="blocking",
                field_name=field_name,
                message=(
                    "The submitted value could not be verified against readable source text. "
                    "Do not fill it from memory or treat the original extraction as proof."
                ),
                original_value=original_value,
                submitted_value=submitted_value,
                expected_value=None,
                recommended_correction="Inspect the original purchase order or upload a clearer source before deciding.",
            )
        )

    for field_name in _REQUIRED_SOURCE_FIELDS:
        compare(field_name, required=True)

    optional_fields = (
        "delivery_date",
        "delivery_address",
        "payment_terms",
        "subtotal",
        "discount",
        "tax",
        "shipping_charges",
    )
    for field_name in optional_fields:
        compare(field_name, required=False)

    submitted_items = submitted.get("line_items")
    source_items = parsed_source.get("line_items")
    submitted_items = submitted_items if isinstance(submitted_items, list) else []
    source_items = source_items if isinstance(source_items, list) else []
    if not submitted_items and source_items:
        item_evidence = _find_evidence(
            "line_items",
            source_items[0].get("product_description")
            if isinstance(source_items[0], Mapping)
            else None,
            pages,
        )
        blocking.append(
            ApprovalFinding(
                code="source_line_items_missing",
                severity="blocking",
                field_name="line_items",
                message="Product lines were found in the source document but are missing from the submitted review.",
                expected_value=f"{len(source_items)} product line(s)",
                evidence=[item_evidence] if item_evidence else [],
                recommended_correction="Add each printed product, quantity, unit, price and line amount; then save and revalidate.",
            )
        )
        if item_evidence:
            evidence.append(item_evidence)
    elif not submitted_items:
        unverified.append("line_items")
        blocking.append(
            ApprovalFinding(
                code="source_line_items_unverified",
                severity="blocking",
                field_name="line_items",
                message="No product lines could be independently verified in the readable source text.",
                recommended_correction="Inspect the original purchase order or provide a clearer copy; do not create product lines from memory.",
            )
        )
    elif submitted_items:
        if source_items and len(submitted_items) != len(source_items):
            blocking.append(
                ApprovalFinding(
                    code="source_line_item_count_mismatch",
                    severity="blocking",
                    field_name="line_items",
                    message="The number of submitted product lines differs from the independent source extraction.",
                    original_value=len(source_items),
                    submitted_value=len(submitted_items),
                    expected_value=len(source_items),
                    recommended_correction="Compare every source row and add or remove lines only as supported by the PDF.",
                )
            )
        for index, submitted_item in enumerate(submitted_items):
            if not isinstance(submitted_item, Mapping):
                continue
            source_item = (
                source_items[index]
                if index < len(source_items) and isinstance(source_items[index], Mapping)
                else {}
            )
            for field_name in (
                "item_number",
                "product_description",
                "quantity",
                "unit_of_measurement",
                "unit_price",
                "line_amount",
            ):
                nested_name = f"line_items[{index + 1}].{field_name}"
                submitted_value = submitted_item.get(field_name)
                source_value = source_item.get(field_name)
                original_items = original_extraction.get("line_items")
                original_item = (
                    original_items[index]
                    if isinstance(original_items, list)
                    and index < len(original_items)
                    and isinstance(original_items[index], Mapping)
                    else {}
                )
                original_value = original_item.get(
                    "product_description",
                    original_item.get("product_name")
                    if field_name == "product_description"
                    else original_item.get(field_name),
                )
                source_evidence = _find_evidence(nested_name, source_value, pages)
                if source_value is not None and source_evidence is not None:
                    evidence.append(source_evidence)
                    expected_values[nested_name] = source_value
                    if not _values_equal(submitted_value, source_value):
                        blocking.append(
                            ApprovalFinding(
                                code="source_line_item_mismatch",
                                severity="blocking",
                                field_name=field_name,
                                line_number=index + 1,
                                message=f"Product line {index + 1} does not match the source for {field_name.replace('_', ' ')}.",
                                original_value=original_value,
                                submitted_value=submitted_value,
                                expected_value=source_value,
                                evidence=[source_evidence],
                                recommended_correction="Correct this line only after comparing it with the original PDF.",
                            )
                        )
                    else:
                        verified.append(nested_name)
                    continue
                if (
                    field_name == "unit_of_measurement"
                    and (
                        submitted_value is None
                        or not str(submitted_value).strip()
                    )
                ):
                    warnings.append(
                        ApprovalFinding(
                            code="line_item_unit_not_verified",
                            severity="info",
                            field_name=field_name,
                            line_number=index + 1,
                            message=f"No unit of measurement could be confirmed for product line {index + 1}. Do not infer one.",
                            original_value=original_value,
                            submitted_value=submitted_value,
                            recommended_correction="Check the printed line. Leave the unit blank if the source does not specify it.",
                        )
                    )
                    continue
                if (
                    submitted_value is not None
                    and str(submitted_value).strip()
                ) or field_name in {
                    "product_description",
                    "quantity",
                    "unit_price",
                }:
                    unverified.append(nested_name)
                    blocking.append(
                        ApprovalFinding(
                            code="source_line_item_unverified",
                            severity="blocking",
                            field_name=field_name,
                            line_number=index + 1,
                            message=f"Product line {index + 1} could not be verified for {field_name.replace('_', ' ')}.",
                            original_value=original_value,
                            submitted_value=submitted_value,
                            recommended_correction="Inspect the matching source row or upload a clearer PDF; do not invent line-item details.",
                        )
                    )

    return (
        list(dict.fromkeys(verified)),
        list(dict.fromkeys(unverified)),
        blocking,
        warnings,
        expected_values,
        evidence,
    )


def build_approval_analysis(
    *,
    document: Mapping[str, Any],
    page_texts: Sequence[str],
    employee_comment: str = "",
    duplicate_document: Mapping[str, Any] | None = None,
    allow_external_fallback: bool = False,
) -> ApprovalAnalysis:
    started = time.perf_counter()
    document_id = str(document.get("document_id") or "")
    revision_id = str(document.get("current_revision_id") or "")
    revision = document.get("current_revision")
    revision = revision if isinstance(revision, Mapping) else {}
    submitted = _review_values(revision.get("reviewed_data"))
    original_extraction = _review_values(document.get("original_ai_extraction"))
    employee_comment = (
        employee_comment.strip()
        or str(document.get("user_comment") or "").strip()
    )[:1000]
    correction_records = document.get("corrections")
    manual_corrections: list[dict[str, Any]] = []
    if isinstance(correction_records, list):
        manual_corrections = [
            {
                "field_name": item.get("field_name"),
                "original_value": item.get("original_value"),
                "corrected_value": item.get("corrected_value"),
                "line_number": item.get("line_index"),
                "timestamp": item.get("corrected_at"),
            }
            for item in correction_records
            if isinstance(item, Mapping)
        ]
    activities = document.get("activities")
    previous_correction_requests: list[dict[str, Any]] = []
    if isinstance(activities, list):
        for item in activities:
            if not isinstance(item, Mapping) or item.get("event_type") != "correction_requested":
                continue
            details = item.get("details")
            details = details if isinstance(details, Mapping) else {}
            previous_correction_requests.append(
                {
                    "summary": item.get("summary"),
                    "reason": details.get("reason"),
                    "occurred_at": item.get("occurred_at"),
                }
            )
    page_texts = tuple(page_texts)
    source_text = "\n\n".join(page_texts)
    source_order, ai_candidate, processing_method = _source_extraction(
        source_text,
        allow_external_fallback=allow_external_fallback,
    )
    source_values = (
        purchase_order_for_review(source_order)
        if source_order is not None
        else {}
    )
    ai_candidate_values = _ai_candidate_values(ai_candidate)
    validation = validate_order(
        submitted,
        document_hash=(
            str(document["document_hash"])
            if document.get("document_hash")
            else None
        ),
    )
    verified, unverified, source_blocking, source_warnings, expected, evidence = (
        _analyze_fields(submitted, source_values, original_extraction, page_texts)
    )
    blocking = [_finding_from_validation(issue) for issue in validation.errors]
    warnings = [_finding_from_validation(issue) for issue in validation.warnings]
    blocking.extend(source_blocking)
    warnings.extend(source_warnings)
    _add_ai_candidate_findings(
        deterministic_values=source_values,
        candidate_values=ai_candidate_values,
        warnings=warnings,
    )
    unsupported = _unsupported_document(page_texts)
    duplicate_is_verified = (
        duplicate_document is not None
        and "purchase_order_number" in verified
        and "buyer_customer_name" in verified
    )
    duplicate_is_approved = (
        duplicate_is_verified
        and str(duplicate_document.get("status", "")).casefold() == "approved"
    )
    if duplicate_is_approved:
        duplicate_po = duplicate_document.get("purchase_order_number")
        blocking.append(
            ApprovalFinding(
                code="duplicate_approved_purchase_order",
                severity="blocking",
                field_name="purchase_order_number",
                message="A matching purchase order is already approved in this organization.",
                submitted_value=submitted.get("purchase_order_number"),
                expected_value=duplicate_po,
                recommended_correction="Review the existing approved record. Do not process this purchase order as a new transaction.",
            )
        )
        expected["duplicate_document_id"] = duplicate_document.get("document_id")
    elif duplicate_is_verified and duplicate_document is not None:
        warnings.append(
            ApprovalFinding(
                code="matching_purchase_order_record",
                severity="warning",
                field_name="purchase_order_number",
                message=(
                    "A matching purchase-order record already exists in this organization "
                    f"with status {duplicate_document.get('status', 'unknown')}."
                ),
                submitted_value=submitted.get("purchase_order_number"),
                expected_value=duplicate_document.get("purchase_order_number"),
                recommended_correction="Open the matching record and confirm whether this is a revised purchase order before deciding.",
            )
        )
        expected["duplicate_document_id"] = duplicate_document.get("document_id")
    if unsupported:
        title = next(
            (line.strip() for line in page_texts[0].splitlines() if line.strip()),
            "Unsupported document",
        )
        document_evidence = ApprovalSourceEvidence(
            field_name="document_type",
            value=title,
            page_number=1,
            excerpt=title[:240],
        )
        blocking.append(
            ApprovalFinding(
                code="unsupported_document_type",
                severity="blocking",
                field_name="document",
                message="The source document is clearly titled as an invoice or delivery document, not a purchase order.",
                evidence=[document_evidence],
                recommended_correction="Do not approve this file as a purchase order. Ask the employee to submit the correct document.",
            )
        )
        evidence.append(document_evidence)

    readable_source = any(page.strip() for page in page_texts)
    if duplicate_is_approved or unsupported:
        recommendation = "recommend_rejection"
        summary = (
            "A confirmed duplicate matches an already approved purchase order."
            if duplicate_is_approved
            else "The source is clearly identified as a different document type."
        )
    elif not readable_source or unverified:
        recommendation = "unable_to_verify"
        summary = (
            "The original source does not provide enough readable evidence to verify this purchase order. "
            "A Manager should inspect the source or request a clearer document."
        )
    elif blocking or any(finding.severity == "warning" for finding in warnings):
        recommendation = "request_correction"
        summary = (
            "The submitted information differs from the source or has validation issues. "
            "Correct the identified fields and revalidate before approval."
        )
    else:
        recommendation = "recommend_approval"
        summary = (
            "The mandatory purchase-order fields and product details were verified against readable source evidence. "
            "Financial validation passed and no blocking discrepancies were identified. Human authorization is still required."
        )

    affected_fields = list(
        dict.fromkeys(
            finding.field_name
            for finding in (*blocking, *warnings)
            if finding.field_name
        )
    )
    corrections = list(
        dict.fromkeys(
            finding.recommended_correction
            for finding in (*blocking, *warnings)
            if finding.recommended_correction
        )
    )
    if recommendation == "request_correction":
        details = [
            f"{finding.field_name.replace('_', ' ')}: "
            f"{finding.message} {finding.recommended_correction or ''}".strip()
            for finding in blocking
            if finding.field_name
        ]
        employee_note = (
            "Please review the original purchase order and correct only information the source supports. "
            + " ".join(details[:3])
            + " Then save and resubmit for Manager review. Do not guess missing supplier or product details."
        )[:2000]
    elif recommendation == "recommend_rejection":
        employee_note = summary + " Please contact your Manager if you believe this finding is incorrect."
    elif recommendation == "unable_to_verify":
        employee_note = (
            "The source could not be reliably verified. Please provide a clearer original purchase order or ask your Manager "
            "to inspect the document manually. No values have been changed."
        )
    else:
        employee_note = None
    if employee_comment:
        summary += (
            f" Employee comment for Manager context: {employee_comment} "
            "This comment is not source evidence; verify any claimed dates or commitments against the original document."
        )
        if employee_note:
            employee_note = (
                f"{employee_note} Your comment has been included in the Manager's review context. "
                "Provide source-backed clarification if requested; no document values were changed."
            )[:2000]

    duration_ms = max(0, round((time.perf_counter() - started) * 1000))
    payload = {
        "document_id": document_id,
        "revision_id": revision_id,
        "recommendation": recommendation,
        "summary": summary,
        "verified_fields": verified,
        "unverified_fields": unverified,
        "blocking_errors": blocking,
        "warnings": warnings,
        "affected_fields": affected_fields,
        "source_document_values": source_values,
        "ai_candidate_values": ai_candidate_values,
        "original_ai_extracted_values": original_extraction,
        "employee_submitted_values": submitted,
        "employee_comment": employee_comment,
        "manual_corrections": manual_corrections,
        "previous_correction_requests": previous_correction_requests,
        "expected_values": expected,
        "source_evidence": evidence,
        "recommended_corrections": corrections,
        "employee_feedback_note": employee_note,
        "processing_method": processing_method,
        "analysis_duration_ms": duration_ms,
        "analyzed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    return ApprovalAnalysis.model_validate(payload)
