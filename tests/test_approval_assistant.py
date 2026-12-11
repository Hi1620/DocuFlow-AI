from __future__ import annotations

import pytest

from modules.ai_engine import ExtractionResult, OllamaError, PurchaseOrder
from backend.services.approval_assistant import build_approval_analysis


def _document(supplier_name: str | None) -> dict:
    reviewed_data = {
        "purchase_order_number": "VRL-PO-2026-103",
        "purchase_order_date": "2026-03-01",
        "buyer_customer_name": "Fictional VRL Buyer",
        "supplier_name": supplier_name,
        "currency": "INR",
        "delivery_address": "Bengaluru, Karnataka, India",
        "line_items": [],
        "grand_total": "100.00",
    }
    return {
        "document_id": "fictional-document",
        "current_revision_id": "fictional-revision",
        "current_revision": {"reviewed_data": reviewed_data},
        "original_ai_extraction": {
            **reviewed_data,
            "supplier_name": "Delivery Address: Bengaluru, Karnataka, India",
        },
        "document_hash": "0" * 64,
    }


def _source_text(supplier_name: str = "Fictional Source Supplier") -> str:
    return (
        "Purchase Order Number: VRL-PO-2026-103\n"
        "Purchase Order Date: 2026-03-01\n"
        "Buyer: Fictional VRL Buyer\n"
        f"Supplier: {supplier_name}\n"
        "Delivery Address: Bengaluru, Karnataka, India\n"
        "Currency: INR\n"
        "Grand Total: INR 100.00"
    )


@pytest.fixture(autouse=True)
def avoid_external_model_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "backend.services.approval_assistant.available_memory_bytes",
        lambda: 0,
    )


def test_missing_supplier_cannot_be_confirmed_from_following_delivery_address(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "backend.services.approval_assistant.available_memory_bytes",
        lambda: 0,
    )
    analysis = build_approval_analysis(
        document=_document("Delivery Address: Bengaluru, Karnataka, India"),
        page_texts=(
            "Purchase Order Number: VRL-PO-2026-103\n"
            "Purchase Order Date: 2026-03-01\n"
            "Buyer: Fictional VRL Buyer\n"
            "Supplier:\n"
            "Delivery Address: Bengaluru, Karnataka, India\n"
            "Currency: INR\n"
            "Grand Total: INR 100.00",
        ),
    )

    assert analysis.recommendation == "unable_to_verify"
    assert analysis.source_document_values["supplier_name"] == ""
    assert "supplier_name" not in analysis.verified_fields
    assert "supplier_name" in analysis.unverified_fields
    finding = next(
        item
        for item in analysis.blocking_errors
        if item.field_name == "supplier_name"
        and item.code == "source_value_unverified"
    )
    assert "Do not fill it from memory" in finding.message


def test_supplier_is_verified_only_from_its_own_labeled_source_value() -> None:
    document = _document("Fictional Source Supplier")
    document["current_revision"]["reviewed_data"]["supplier_name"] = (
        "Fictional Source Supplier"
    )
    analysis = build_approval_analysis(
        document=document,
        page_texts=(_source_text(),),
    )

    assert analysis.source_document_values["supplier_name"] == "Fictional Source Supplier"
    assert "supplier_name" in analysis.verified_fields
    assert "supplier_name" not in analysis.unverified_fields


def test_financial_mismatch_reports_source_value_without_changing_review() -> None:
    document = _document("Fictional Source Supplier")
    document["current_revision"]["reviewed_data"]["supplier_name"] = (
        "Fictional Source Supplier"
    )
    document["current_revision"]["reviewed_data"]["grand_total"] = "110.00"
    before = dict(document["current_revision"]["reviewed_data"])

    employee_comment = "The supplier has not confirmed the delivery date."
    analysis = build_approval_analysis(
        document=document,
        page_texts=(_source_text(),),
        employee_comment=employee_comment,
    )

    finding = next(
        item
        for item in analysis.blocking_errors
        if item.code == "source_submission_mismatch"
        and item.field_name == "grand_total"
    )
    assert finding.submitted_value == "110.00"
    assert finding.expected_value == "100.0"
    assert analysis.employee_comment == employee_comment
    assert employee_comment in analysis.summary
    assert "included in the Manager's review context" in analysis.employee_feedback_note
    assert document["current_revision"]["reviewed_data"] == before


def test_approved_duplicate_is_only_recommended_for_rejection_when_source_is_verified() -> None:
    document = _document("Fictional Source Supplier")
    document["current_revision"]["reviewed_data"]["supplier_name"] = (
        "Fictional Source Supplier"
    )
    analysis = build_approval_analysis(
        document=document,
        page_texts=(_source_text(),),
        duplicate_document={
            "document_id": "fictional-approved-duplicate",
            "status": "Approved",
            "purchase_order_number": "VRL-PO-2026-103",
        },
    )

    assert analysis.recommendation == "recommend_rejection"
    assert any(
        finding.code == "duplicate_approved_purchase_order"
        for finding in analysis.blocking_errors
    )


def test_invoice_without_purchase_order_marker_is_not_recommended_for_approval() -> None:
    analysis = build_approval_analysis(
        document=_document("Fictional Source Supplier"),
        page_texts=("TAX INVOICE\nInvoice Number: FICTIONAL-001",),
    )

    assert analysis.recommendation == "recommend_rejection"
    assert any(
        finding.code == "unsupported_document_type"
        for finding in analysis.blocking_errors
    )


def test_complete_source_verified_order_can_be_recommended_for_human_approval() -> None:
    document = _document("Fictional Source Supplier")
    reviewed = document["current_revision"]["reviewed_data"]
    reviewed["supplier_name"] = "Fictional Source Supplier"
    reviewed["line_items"] = [
        {
            "item_number": "1",
            "product_description": "Fictional Carton",
            "quantity": "2",
            "unit_of_measurement": "pcs",
            "unit_price": "10.00",
            "line_amount": "20.00",
        }
    ]
    reviewed["subtotal"] = "20.00"
    reviewed["grand_total"] = "20.00"
    page_text = (
        "Purchase Order Number: VRL-PO-2026-103\n"
        "Purchase Order Date: 2026-03-01\n"
        "Buyer: Fictional VRL Buyer\n"
        "Supplier: Fictional Source Supplier\n"
        "Delivery Address: Bengaluru, Karnataka, India\n"
        "Currency: INR\n"
        "Item Number\nDescription\nQuantity\nUnit of Measure\n"
        "Unit Price\nLine Amount\n1\nFictional Carton\n2\npcs\n"
        "10.00\n20.00\nSubtotal: INR 20.00\nGrand Total: INR 20.00"
    )

    analysis = build_approval_analysis(document=document, page_texts=(page_text,))

    assert analysis.recommendation == "recommend_approval"
    assert not analysis.blocking_errors
    assert "supplier_name" in analysis.verified_fields
    assert analysis.processing_method == "deterministic"


def test_missing_product_lines_without_source_evidence_are_unverifiable() -> None:
    analysis = build_approval_analysis(
        document=_document("Fictional Source Supplier"),
        page_texts=(_source_text(),),
    )

    assert analysis.recommendation == "unable_to_verify"
    assert "line_items" in analysis.unverified_fields
    assert any(
        finding.code == "source_line_items_unverified"
        for finding in analysis.blocking_errors
    )


def test_ai_supplier_candidate_never_overrides_missing_deterministic_supplier(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "backend.services.approval_assistant.available_memory_bytes",
        lambda: 2 * 1024 * 1024 * 1024,
    )
    ai_candidate = PurchaseOrder(
        purchase_order_number="VRL-PO-2026-103",
        purchase_order_date="2026-03-01",
        buyer_customer_name="Fictional VRL Buyer",
        supplier_name="Bengaluru, Karnataka, India",
        currency="INR",
        delivery_date=None,
        delivery_address="Bengaluru, Karnataka, India",
        payment_terms=None,
        line_items=None,
        subtotal=None,
        discount=None,
        tax=None,
        shipping_charges=None,
        grand_total=100,
    )
    monkeypatch.setattr(
        "backend.services.approval_assistant.extract_purchase_order",
        lambda *args, **kwargs: ExtractionResult(
            purchase_order=ai_candidate,
            processing_seconds=0.01,
            model="fictional Qwen test model",
            provider="ollama",
        ),
    )

    analysis = build_approval_analysis(
        document=_document("Delivery Address: Bengaluru, Karnataka, India"),
        page_texts=(
            "Purchase Order Number: VRL-PO-2026-103\n"
            "Purchase Order Date: 2026-03-01\n"
            "Buyer: Fictional VRL Buyer\n"
            "Supplier:\n"
            "Delivery Address: Bengaluru, Karnataka, India\n"
            "Currency: INR\n"
            "Grand Total: INR 100.00",
        ),
    )

    assert analysis.processing_method == "deterministic+ollama"
    assert analysis.ai_candidate_values["supplier_name"] == (
        "Bengaluru, Karnataka, India"
    )
    assert "supplier_name" not in analysis.verified_fields
    assert "supplier_name" in analysis.unverified_fields
    assert any(
        finding.code == "ai_candidate_unverified"
        and finding.field_name == "supplier_name"
        for finding in analysis.warnings
    )


def test_local_ai_failure_keeps_deterministic_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "backend.services.approval_assistant.available_memory_bytes",
        lambda: 2 * 1024 * 1024 * 1024,
    )

    def fail_local_ai(*args, **kwargs):
        raise OllamaError(
            "Fictional local provider failure.",
            fallback_reason="ollama_unavailable",
        )

    monkeypatch.setattr(
        "backend.services.approval_assistant.extract_purchase_order",
        fail_local_ai,
    )
    analysis = build_approval_analysis(
        document=_document("Fictional Source Supplier"),
        page_texts=(_source_text(),),
    )

    assert analysis.processing_method == "deterministic_fallback"
    assert analysis.ai_candidate_values == {}
    assert "supplier_name" in analysis.verified_fields


def test_low_memory_skips_model_call_and_preserves_deterministic_analysis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "backend.services.approval_assistant.available_memory_bytes",
        lambda: 1,
    )

    def forbidden_model_call(*args, **kwargs):
        del args, kwargs
        pytest.fail("The optional local model must not be called below the memory threshold.")

    monkeypatch.setattr(
        "backend.services.approval_assistant.extract_purchase_order",
        forbidden_model_call,
    )
    document = _document("Fictional Source Supplier")
    document["current_revision"]["reviewed_data"]["supplier_name"] = (
        "Fictional Source Supplier"
    )

    analysis = build_approval_analysis(
        document=document,
        page_texts=(_source_text(),),
    )

    assert analysis.processing_method == "deterministic_low_memory"
    assert "supplier_name" in analysis.verified_fields
