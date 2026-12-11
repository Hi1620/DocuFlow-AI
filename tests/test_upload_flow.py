from pathlib import Path
from io import BytesIO
from unittest.mock import patch

import openpyxl
import pymupdf
from PIL import Image
from streamlit.testing.v1 import AppTest

from backend.security import create_user
from modules.ai_engine import (
    ExtractionResult,
    INSUFFICIENT_MEMORY_MESSAGE,
    OllamaError,
    parse_extraction_response,
)
from modules.database import (
    get_database_path,
    get_document,
    list_documents,
    save_user_signature,
)

_APPROVER_PASSWORD = "FictionalApprover123"


def make_purchase_order_pdf(extra_text: str = "") -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text(
        (72, 72),
        "Purchase Order PO-TEST-1\nBuyer: Fictional Retail\nSupplier: Example Goods\n"
        + extra_text,
    )
    content = document.tobytes()
    document.close()
    return content


def make_complete_purchase_order_pdf() -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text(
        (72, 72),
        """\
PURCHASE ORDER
PO Number: PO-TEST-7281
Order date: 2026-11-02    Delivery date: 2026-11-18
BUYER
Juniper Retail
SUPPLIER
Harbor Supply
Ship to: Juniper Retail, 12 Market Street
Currency: USD | Payment terms: Net 30 days
Item
Product description
Qty
Unit
Unit price
Amount
1
Cotton towels
12
PCS
5.00
60.00
Subtotal
60.00
Discount
0.00
Tax
4.80
Shipping
2.00
Grand total (USD)
66.80
""",
    )
    content = document.tobytes()
    document.close()
    return content


def open_upload_page() -> AppTest:
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(app_path, default_timeout=20).run()
    next(button for button in app.button if button.label == "Upload Document").click().run()
    return app


def _authorize_approver_in_database() -> dict:
    account = create_user(
        full_name="Fictional Test Approver",
        email="approver@fictional.test",
        password=_APPROVER_PASSWORD,
        role="super_admin",
        organization_id=None,
    )
    signature_image = BytesIO()
    Image.new("RGB", (80, 24), "white").save(signature_image, format="PNG")
    save_user_signature(
        user_id=account["user_id"],
        organization_id=None,
        image_data=signature_image.getvalue(),
        mime_type="image/png",
    )
    return account


def _enter_approval_credentials(app: AppTest) -> None:
    _authorize_approver_in_database()
    next(field for field in app.text_input if field.label == "Reviewer work email").set_value(
        "approver@fictional.test"
    ).run()
    next(field for field in app.text_input if field.label == "Reviewer password").set_value(
        _APPROVER_PASSWORD
    ).run()
    next(field for field in app.text_input if field.label == "Approver work email").set_value(
        "approver@fictional.test"
    ).run()
    next(field for field in app.text_input if field.label == "Approver password").set_value(
        _APPROVER_PASSWORD
    ).run()


def test_uploaded_pdf_can_be_extracted_and_survives_reruns() -> None:
    expected_result = ExtractionResult(
        purchase_order=parse_extraction_response(
            '{"purchase_order_number":"PO-TEST-1",'
            '"purchase_order_date":"2026-04-12",'
            '"buyer_customer_name":"Fictional Retail",'
            '"supplier_name":"Example Goods",'
            '"currency":"EUR",'
            '"line_items":[{"item_number":"1","product_name":"Test item",'
            '"quantity":2,"unit_of_measurement":"pcs","unit_price":10,'
            '"line_amount":20}],'
            '"subtotal":20,"discount":0,"tax":0,"shipping_charges":0,'
            '"grand_total":20}'
        ),
        processing_seconds=0.42,
        model="qwen2.5:1.5b",
    )
    with patch("views.upload.extract_purchase_order", return_value=expected_result) as extract:
        app = open_upload_page()
        app.file_uploader[0].set_value(
            ("fictional_po.pdf", make_purchase_order_pdf(), "application/pdf")
        ).run()
        assert not app.exception
        assert any("fictional_po.pdf" in item.value for item in app.markdown)

        next(button for button in app.button if button.label == "Process document").click().run()

        assert not app.exception
        assert any("Extracted details" in item.value for item in app.markdown)
        assert any(
            item.label == "Purchase order number" and item.value == "PO-TEST-1"
            for item in app.text_input
        )
        assert app.session_state["purchase_order_extraction_hash"]
        assert app.session_state["review_pdf_info"]["info"].text == ""
        extract.assert_called_once()

        app.run()
        extract.assert_called_once()


def test_deterministic_extraction_reaches_approval_and_excel_export() -> None:
    with patch(
        "modules.ai_engine._extract_with_ollama",
        side_effect=AssertionError("Complete local extraction must not call Ollama."),
    ):
        app = open_upload_page()
        app.file_uploader[0].set_value(
            ("local_po.pdf", make_complete_purchase_order_pdf(), "application/pdf")
        ).run()
        next(button for button in app.button if button.label == "Process document").click().run()

        assert not app.exception
        assert app.session_state["purchase_order_extraction_result"].model == (
            "PyMuPDF deterministic text parser"
        )
        assert app.session_state["review_processing_metrics"]["validation_status"] == (
            "checks_passed"
        )
        assert app.session_state["review_processing_metrics"]["total_processing_seconds"] < 1
        _enter_approval_credentials(app)
        next(
            checkbox
            for checkbox in app.checkbox
            if checkbox.label.startswith("I have checked the fields")
        ).check().run()
        next(button for button in app.button if button.label == "Save review").click().run()
        assert not app.error, [item.value for item in app.error]
        next(
            checkbox
            for checkbox in app.checkbox
            if checkbox.label.startswith("I explicitly consent")
        ).check().run()
        approval = next(
            button for button in app.button if button.label == "Approve and prepare Excel"
        )
        assert not approval.disabled
        approval.click().run()

    assert not app.exception
    assert not app.error, [item.value for item in app.error]
    workbook = openpyxl.load_workbook(
        BytesIO(app.session_state["review_excel_workbook"]["bytes"])
    )
    assert workbook.sheetnames == [
        "PO Summary",
        "Purchase Order Data",
        "Product Analysis",
        "Validation and Audit",
    ]
    assert workbook["Purchase Order Data"]["A2"].value == "PO-TEST-7281"


def test_legacy_processing_marker_is_recovered_for_safe_retry() -> None:
    app = open_upload_page()
    app.file_uploader[0].set_value(
        ("recoverable_po.pdf", make_purchase_order_pdf(), "application/pdf")
    ).run()
    digest = app.session_state["purchase_order_upload_hash"]
    app.session_state["review_processing_hash"] = digest

    app.run()

    assert not app.exception
    assert any("interrupted processing state was cleared" in item.value for item in app.warning)
    retry = next(button for button in app.button if button.label == "Process document")
    assert not retry.disabled


def test_processing_marker_without_timestamp_is_recovered_for_safe_retry() -> None:
    app = open_upload_page()
    app.file_uploader[0].set_value(
        ("timestamp_missing_po.pdf", make_purchase_order_pdf(), "application/pdf")
    ).run()
    digest = app.session_state["purchase_order_upload_hash"]
    app.session_state["review_processing_hash"] = {"digest": digest}

    app.run()

    assert not app.exception
    assert "review_processing_hash" not in app.session_state
    assert any("interrupted processing state was cleared" in item.value for item in app.warning)


def test_upload_preview_is_collapsed_lazy_and_pdf_text_is_cached() -> None:
    from modules.pdf_reader import read_pdf_document, render_pdf_page

    with (
        patch("views.upload.read_pdf_document", wraps=read_pdf_document) as read_pdf,
        patch("views.upload.render_pdf_page", wraps=render_pdf_page) as render_page,
    ):
        app = open_upload_page()
        app.file_uploader[0].set_value(
            ("fictional_po.pdf", make_purchase_order_pdf(), "application/pdf")
        ).run()

        assert not app.exception
        read_pdf.assert_called_once()
        render_page.assert_not_called()
        next(button for button in app.button if button.label == "View preview").click().run()
        render_page.assert_called_once()
        assert any(button.label == "Hide preview" for button in app.button)

        next(button for button in app.button if button.label == "Hide preview").click().run()
        assert render_page.call_count == 1
        assert any(button.label == "View preview" for button in app.button)
        read_pdf.assert_called_once()


def test_memory_failure_shows_retry_and_does_not_save_extraction() -> None:
    with patch(
        "views.upload.extract_purchase_order",
        side_effect=OllamaError(INSUFFICIENT_MEMORY_MESSAGE),
    ):
        app = open_upload_page()
        app.file_uploader[0].set_value(
            ("fictional_po.pdf", make_purchase_order_pdf(), "application/pdf")
        ).run()
        next(button for button in app.button if button.label == "Process document").click().run()

    assert not app.exception
    assert any(INSUFFICIENT_MEMORY_MESSAGE in item.value for item in app.error)
    assert any(button.label == "Retry processing" for button in app.button)
    assert "review_processing_hash" not in app.session_state
    assert list_documents(get_database_path()).empty
    assert "purchase_order_extraction_result" not in app.session_state


def test_ai_failure_keeps_deterministic_fields_for_retry() -> None:
    with patch(
        "modules.ai_engine._extract_with_ollama",
        side_effect=OllamaError("The local AI request timed out."),
    ):
        app = open_upload_page()
        app.file_uploader[0].set_value(
            (
                "partial_po.pdf",
                make_purchase_order_pdf(
                    "PO Number: PO-PARTIAL-1\nBuyer: North Star Retail\n"
                    "Supplier: Example Goods\nCurrency: EUR"
                ),
                "application/pdf",
            )
        ).run()
        next(button for button in app.button if button.label == "Process document").click().run()

    assert not app.exception
    partial = app.session_state["review_partial_extraction"]
    assert partial.purchase_order_number == "PO-PARTIAL-1"
    assert partial.buyer_customer_name == "Fictional Retail"
    assert any("timed out" in item.value for item in app.error)
    assert any(item.label == "Recovered fields retained for this document" for item in app.expander)
    assert any(button.label == "Retry processing" for button in app.button)
    assert "review_processing_hash" not in app.session_state


def test_employee_can_approve_then_editing_invalidates_approval() -> None:
    expected_result = ExtractionResult(
        purchase_order=parse_extraction_response(
            '{"purchase_order_number":"PO-TEST-1",'
            '"purchase_order_date":"2026-04-12",'
            '"buyer_customer_name":"Fictional Retail",'
            '"supplier_name":"Example Goods",'
            '"currency":"EUR",'
            '"line_items":[{"item_number":"1","product_name":"Test item",'
            '"quantity":2,"unit_of_measurement":"pcs","unit_price":10,'
            '"line_amount":20}],'
            '"subtotal":20,"discount":0,"tax":0,"shipping_charges":0,'
            '"grand_total":20}'
        ),
        processing_seconds=0.42,
        model="qwen2.5:1.5b",
    )
    with patch("views.upload.extract_purchase_order", return_value=expected_result):
        app = open_upload_page()
        app.file_uploader[0].set_value(
            ("fictional_po.pdf", make_purchase_order_pdf(), "application/pdf")
        ).run()
        next(button for button in app.button if button.label == "Process document").click().run()

        assert not app.exception
        _enter_approval_credentials(app)
        confirmation = next(
            checkbox
            for checkbox in app.checkbox
            if checkbox.label.startswith("I have checked the fields")
        )
        confirmation.check().run()
        next(button for button in app.button if button.label == "Save review").click().run()
        next(
            checkbox
            for checkbox in app.checkbox
            if checkbox.label.startswith("I explicitly consent")
        ).check().run()
        next(
            button for button in app.button if button.label == "Approve and prepare Excel"
        ).click().run()

        assert not app.exception
        assert not app.error, [item.value for item in app.error]
        assert app.session_state["review_approval"] is not None
        document_id = app.session_state["review_active_document_id"]
        record = get_document(document_id, get_database_path())
        assert record["status"] == "Approved"
        assert app.session_state["review_excel_workbook"]["bytes"]

        next(button for button in app.button if button.label == "Edit approved data").click().run()
        next(
            field for field in app.text_input if field.label == "Purchase order number"
        ).set_value("PO-EDITED").run()
        assert not app.exception
        assert app.session_state["review_approval"] is None
        assert app.session_state["review_current_data"]["purchase_order_number"] == "PO-EDITED"
        record = get_document(document_id, get_database_path())
        assert record["status"] == "Needs Review"
        assert record["revision_number"] == 2
        assert record["approved_revision_id"] != record["current_revision_id"]


def test_persisted_document_is_visible_in_history() -> None:
    expected_result = ExtractionResult(
        purchase_order=parse_extraction_response(
            '{"purchase_order_number":"PO-TEST-1",'
            '"purchase_order_date":"2026-04-12",'
            '"buyer_customer_name":"Fictional Retail",'
            '"supplier_name":"Example Goods",'
            '"currency":"EUR",'
            '"line_items":[{"item_number":"1","product_name":"Test item",'
            '"quantity":2,"unit_of_measurement":"pcs","unit_price":10,'
            '"line_amount":20}],'
            '"subtotal":20,"discount":0,"tax":0,"shipping_charges":0,'
            '"grand_total":20}'
        ),
        processing_seconds=0.42,
        model="qwen2.5:1.5b",
    )
    with patch("views.upload.extract_purchase_order", return_value=expected_result):
        app = open_upload_page()
        app.file_uploader[0].set_value(
            ("fictional_po.pdf", make_purchase_order_pdf(), "application/pdf")
        ).run()
        next(button for button in app.button if button.label == "Process document").click().run()
        next(button for button in app.button if button.label == "Document History").click().run()

        assert not app.exception
        assert any("PO-TEST-1" in str(table.value) for table in app.dataframe)
        assert list_documents(get_database_path()).iloc[0]["document_name"] == "fictional_po.pdf"


def test_exact_duplicate_upload_offers_existing_record_without_reprocessing() -> None:
    expected_result = ExtractionResult(
        purchase_order=parse_extraction_response(
            '{"purchase_order_number":"PO-TEST-1","purchase_order_date":"2026-04-12",'
            '"buyer_customer_name":"Fictional Retail","supplier_name":"Example Goods",'
            '"currency":"EUR","line_items":[],"subtotal":0,"discount":0,"tax":0,'
            '"shipping_charges":0,"grand_total":0}'
        ),
        processing_seconds=0.25,
        model="qwen2.5:1.5b",
    )
    pdf_content = make_purchase_order_pdf()
    with patch("views.upload.extract_purchase_order", return_value=expected_result) as extract:
        first = open_upload_page()
        first.file_uploader[0].set_value(
            ("fictional_po.pdf", pdf_content, "application/pdf")
        ).run()
        next(button for button in first.button if button.label == "Process document").click().run()
        assert not first.exception
        assert len(list_documents(get_database_path())) == 1

        second = open_upload_page()
        second.file_uploader[0].set_value(
            ("same_fictional_po.pdf", pdf_content, "application/pdf")
        ).run()

        assert not second.exception
        assert any("already been processed" in item.value for item in second.warning)
        assert any(button.label == "Open existing record" for button in second.button)
        extract.assert_called_once()


def test_business_duplicate_requires_explicit_revised_document_choice() -> None:
    expected_result = ExtractionResult(
        purchase_order=parse_extraction_response(
            '{"purchase_order_number":"PO-TEST-1","purchase_order_date":"2026-04-12",'
            '"buyer_customer_name":"Fictional Retail","supplier_name":"Example Goods",'
            '"currency":"EUR","line_items":[],"subtotal":0,"discount":0,"tax":0,'
            '"shipping_charges":0,"grand_total":0}'
        ),
        processing_seconds=0.25,
        model="qwen2.5:1.5b",
    )
    with patch("views.upload.extract_purchase_order", return_value=expected_result):
        first = open_upload_page()
        first.file_uploader[0].set_value(
            ("first_fictional_po.pdf", make_purchase_order_pdf(), "application/pdf")
        ).run()
        next(button for button in first.button if button.label == "Process document").click().run()
        original_id = list_documents(get_database_path()).iloc[0]["document_id"]

        second = open_upload_page()
        second.file_uploader[0].set_value(
            (
                "revised_fictional_po.pdf",
                make_purchase_order_pdf("Revision 2"),
                "application/pdf",
            )
        ).run()
        next(button for button in second.button if button.label == "Process document").click().run()

        assert not second.exception
        assert len(list_documents(get_database_path())) == 1
        assert any("same buyer and PO number" in item.value for item in second.warning)
        next(
            button
            for button in second.button
            if button.label == "Continue as revised purchase order"
        ).click().run()
        records = list_documents(get_database_path())
        assert not second.exception
        assert len(records) == 2
        revised_id = next(
            value for value in records["document_id"] if value != original_id
        )
        assert get_document(revised_id, get_database_path())["parent_document_id"] == original_id


def test_calculated_line_amount_requires_explicit_confirmation() -> None:
    expected_result = ExtractionResult(
        purchase_order=parse_extraction_response(
            '{"purchase_order_number":"PO-TEST-2",'
            '"purchase_order_date":"2026-04-12",'
            '"buyer_customer_name":"Fictional Retail",'
            '"supplier_name":"Example Goods",'
            '"currency":"EUR",'
            '"line_items":[{"item_number":"1","product_name":"Test item",'
            '"quantity":2,"unit_of_measurement":"pcs","unit_price":10,'
            '"line_amount":19}],'
            '"subtotal":19,"discount":0,"tax":0,"shipping_charges":0,'
            '"grand_total":19}'
        ),
        processing_seconds=0.42,
        model="qwen2.5:1.5b",
    )
    with patch("views.upload.extract_purchase_order", return_value=expected_result):
        app = open_upload_page()
        app.file_uploader[0].set_value(
            ("fictional_po.pdf", make_purchase_order_pdf(), "application/pdf")
        ).run()
        next(button for button in app.button if button.label == "Process document").click().run()

        apply_button = next(
            button for button in app.button if button.label == "Use calculated amount for line 1"
        )
        assert apply_button.disabled
        confirmation = next(
            checkbox
            for checkbox in app.checkbox
            if checkbox.label.startswith("I confirm the printed line amount")
        )
        confirmation.check().run()
        next(
            button
            for button in app.button
            if button.label == "Use calculated amount for line 1"
        ).click().run()

        assert not app.exception
        assert app.session_state["review_current_data"]["line_items"][0]["line_amount"] == "20.00"
        assert any(
            item["field_name"] == "line_amount"
            for item in app.session_state["review_correction_history"]
        )


def test_employee_can_defer_and_reject_a_document() -> None:
    expected_result = ExtractionResult(
        purchase_order=parse_extraction_response(
            '{"purchase_order_number":"PO-TEST-3",'
            '"purchase_order_date":"2026-04-12",'
            '"buyer_customer_name":"Fictional Retail",'
            '"supplier_name":"Example Goods",'
            '"currency":"EUR",'
            '"line_items":[{"item_number":"1","product_name":"Test item",'
            '"quantity":2,"unit_of_measurement":"pcs","unit_price":10,'
            '"line_amount":20}],'
            '"subtotal":20,"discount":0,"tax":0,"shipping_charges":0,'
            '"grand_total":20}'
        ),
        processing_seconds=0.42,
        model="qwen2.5:1.5b",
    )
    with patch("views.upload.extract_purchase_order", return_value=expected_result):
        app = open_upload_page()
        app.file_uploader[0].set_value(
            ("fictional_po.pdf", make_purchase_order_pdf(), "application/pdf")
        ).run()
        next(button for button in app.button if button.label == "Process document").click().run()
        next(button for button in app.button if button.label == "Defer for later").click().run()
        assert app.session_state["review_decision"]["status"] == "Deferred"

        next(field for field in app.text_input if field.label == "Reason for rejection").set_value(
            "This is a fictional rejection test."
        ).run()
        next(button for button in app.button if button.label == "Reject document").click().run()
        assert app.session_state["review_decision"]["status"] == "Rejected"
        record = get_document(
            app.session_state["review_active_document_id"],
            get_database_path(),
        )
        assert record["status"] == "Rejected"


def test_failed_extraction_shows_retry_and_not_extracted_results() -> None:
    with patch(
        "views.upload.extract_purchase_order",
        side_effect=OllamaError("The local AI request timed out."),
    ) as extract:
        app = open_upload_page()
        app.file_uploader[0].set_value(
            ("fictional_po.pdf", make_purchase_order_pdf(), "application/pdf")
        ).run()
        next(button for button in app.button if button.label == "Process document").click().run()

        assert not app.exception
        assert any("timed out" in item.value for item in app.error)
        assert app.session_state.get("purchase_order_extraction_result") is None
        assert app.session_state["purchase_order_extraction_error"] == "The local AI request timed out."
        assert any(button.label == "Retry processing" for button in app.button)
        extract.assert_called_once()
