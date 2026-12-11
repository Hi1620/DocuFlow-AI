from datetime import datetime
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sqlite3

import openpyxl
import pytest
from PIL import Image

from modules.database import (
    ApprovalError,
    approve_document,
    create_document_record,
    get_document,
    initialize_database,
    reject_document,
    save_document_review,
)
from modules.excel_export import ExportNotAllowedError, create_excel_workbook


def _data() -> dict:
    return {
        "purchase_order_number": "PO-700",
        "purchase_order_date": "2026-03-08",
        "buyer_customer_name": "Fictional Outfitters",
        "supplier_name": "Example Manufacturing",
        "currency": "USD",
        "delivery_date": "2026-04-15",
        "delivery_address": "5 Fictional Way",
        "payment_terms": "Net 30",
        "line_items": [
            {
                "item_number": "A1",
                "product_description": "Fictional insulated bottle",
                "quantity": "12",
                "unit_of_measurement": "pcs",
                "unit_price": "4.25",
                "line_amount": "51.00",
            },
            {
                "item_number": "B2",
                "product_description": "Fictional travel mug",
                "quantity": "4",
                "unit_of_measurement": "pcs",
                "unit_price": "8.00",
                "line_amount": "32.00",
            },
        ],
        "subtotal": "83.00",
        "discount": None,
        "tax": 0,
        "shipping_charges": None,
        "grand_total": "83.00",
    }


def _seed_test_approver(path: Path) -> tuple[str, dict]:
    initialize_database(path)
    with sqlite3.connect(path) as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO users (
                user_id, full_name, email, password_hash, role, access_role,
                organization_id, department, designation, status,
                must_change_password, created_at, updated_at
            ) VALUES (
                'export-test-approver', 'Fictional Export Approver',
                'export-approver@fictional.test', 'not-used', 'admin', NULL,
                NULL, '', '', 'active', 0,
                '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00'
            )
            """
        )
    image = Image.new("RGB", (80, 24), "white")
    output = BytesIO()
    image.save(output, format="PNG")
    return "export-test-approver", {
        "method": "employee_signature",
        "signature_consent": True,
        "signature_data": output.getvalue(),
        "signature_mime_type": "image/png",
        "authorized_by_user_id": "export-test-approver",
        "authorized_by_name": "Fictional Export Approver",
        "authorized_by_role": "admin",
    }


def _create(path: Path, *, status: str = "Needs Review") -> dict:
    data = _data()
    document = create_document_record(
        document_id=f"document-{status.lower().replace(' ', '-')}",
        revision_id=f"revision-{status.lower().replace(' ', '-')}",
        document_name="PO-700_Fictional.pdf",
        document_hash=hashlib.sha256(status.encode()).hexdigest(),
        original_ai_extraction=data,
        reviewed_data=data,
        validation_summary={"status": "checks_passed", "error_count": 0, "warning_count": 0},
        timings={"ai_extraction_duration": 2.5},
        database_path=path,
    )
    if status in {"Approved", "Awaiting Approval"}:
        approver_id, authorization = _seed_test_approver(path)
        save_document_review(
            document_id=document["document_id"],
            expected_revision_id=document["current_revision_id"],
            original_ai_extraction=data,
            reviewed_data=data,
            validation_summary={"status": "checks_passed", "error_count": 0, "warning_count": 0},
            reviewer_user_id=approver_id,
            database_path=path,
        )
    if status == "Approved":
        approve_document(
            document_id=document["document_id"],
            revision_id=document["current_revision_id"],
            employee_name="Fictional Export Approver",
            validation_summary={"error_count": 0, "warning_count": 0},
            employee_confirmed=True,
            warnings_acknowledged=True,
            approved_by_user_id=approver_id,
            authorization=authorization,
            database_path=path,
        )
    elif status == "Rejected":
        reject_document(
            document_id=document["document_id"],
            revision_id=document["current_revision_id"],
            employee_name="Fictional Reviewer",
            reason="This test record is fictional.",
            database_path=path,
        )
    return get_document(document["document_id"], path)


def test_export_contains_four_sheets_expected_data_and_safe_text(
    tmp_path: Path,
) -> None:
    path = tmp_path / "docuflow.db"
    approver_id, authorization = _seed_test_approver(path)
    source = _data()
    source["line_items"][1]["unit_of_measurement"] = "boxes"
    document = create_document_record(
        document_id="export-document",
        revision_id="export-revision",
        document_name="PO-700_Fictional.pdf",
        document_hash="c" * 64,
        original_ai_extraction=source,
        reviewed_data=source,
        validation_summary={"status": "checks_passed", "error_count": 0, "warning_count": 0},
        timings={"ai_extraction_duration": 2.5},
        database_path=path,
    )
    reviewed = dict(source, buyer_customer_name='=HYPERLINK("https://example.invalid","Open")')
    save_document_review(
        document_id=document["document_id"],
        expected_revision_id=document["current_revision_id"],
        original_ai_extraction=source,
        reviewed_data=reviewed,
        validation_summary={"status": "checks_passed", "error_count": 0, "warning_count": 0},
        corrections=[
            {
                "field_name": "buyer_customer_name",
                "original_value": "Fictional Outfitters",
                "corrected_value": reviewed["buyer_customer_name"],
                "timestamp": "2026-12-09T10:00:00+00:00",
            }
        ],
        reviewer_user_id=approver_id,
        database_path=path,
    )
    approve_document(
        document_id=document["document_id"],
        revision_id=document["current_revision_id"],
        employee_name="Fictional Export Approver",
        validation_summary={"error_count": 0, "warning_count": 0},
        employee_confirmed=True,
        warnings_acknowledged=True,
        approved_by_user_id=approver_id,
        authorization=authorization,
        database_path=path,
    )

    workbook_bytes = create_excel_workbook(document["document_id"], path)
    workbook = openpyxl.load_workbook(BytesIO(workbook_bytes), data_only=False)

    assert workbook.sheetnames == [
        "PO Summary",
        "Purchase Order Data",
        "Product Analysis",
        "Validation and Audit",
    ]
    assert all(sheet.sheet_view.showGridLines is False for sheet in workbook.worksheets)
    summary_sheet = workbook["PO Summary"]
    assert summary_sheet["A2"].value is not None
    order = workbook["Purchase Order Data"]
    assert order["A1"].value == "Purchase order number"
    assert order["C2"].value == reviewed["buyer_customer_name"]
    assert order["C2"].data_type == "s"
    assert isinstance(order["B2"].value, datetime)
    assert order["B2"].number_format == "yyyy-mm-dd"
    assert order["I2"].data_type == "n"
    assert order["I2"].value == 83
    assert order["J2"].value in (None, "")
    assert isinstance(order["N2"].value, datetime)
    assert order["N2"].number_format == "yyyy-mm-dd hh:mm"
    assert order.column_dimensions["I"].width >= 25
    assert str(summary_sheet.page_setup.paperSize) == str(summary_sheet.PAPERSIZE_A4)
    assert summary_sheet.page_setup.orientation == "landscape"
    assert len(summary_sheet._images) == 1
    assert summary_sheet._images[0].width <= 210

    analysis = workbook["Product Analysis"]
    assert analysis["A8"].value == "pcs"
    assert analysis["B8"].value == 12
    assert analysis["A9"].value == "boxes"
    assert analysis["B9"].value == 4
    assert analysis.tables["ProductValueDistribution"]
    assert len(analysis._charts) == 1
    chart = analysis._charts[0]
    category_reference = chart.ser[0].cat.strRef or chart.ser[0].cat.numRef
    assert category_reference is not None
    assert "$B$" in category_reference.f
    assert chart.dLbls.showVal is True

    audit = workbook["Validation and Audit"]
    assert audit.tables["AuditSummary"]
    assert any(
        cell.value == "Human Review Completed"
        for row in audit.iter_rows()
        for cell in row
    )
    assert audit.tables["CorrectionHistory"]


def test_export_is_blocked_for_unapproved_rejected_and_invalidated_records(
    tmp_path: Path,
) -> None:
    path = tmp_path / "docuflow.db"
    pending = _create(path)
    with pytest.raises(ExportNotAllowedError):
        create_excel_workbook(pending["document_id"], path)

    reviewed = _create(path, status="Awaiting Approval")
    assert reviewed["reviewed_by_user_id"] == "export-test-approver"
    with pytest.raises(ExportNotAllowedError):
        create_excel_workbook(reviewed["document_id"], path)

    rejected = _create(path, status="Rejected")
    with pytest.raises(ExportNotAllowedError):
        create_excel_workbook(rejected["document_id"], path)

    approved = _create(path, status="Approved")
    edited = dict(
        approved["current_revision"]["reviewed_data"],
        purchase_order_number="PO-700-UPDATED",
    )
    save_document_review(
        document_id=approved["document_id"],
        expected_revision_id=approved["current_revision_id"],
        original_ai_extraction=approved["original_ai_extraction"],
        reviewed_data=edited,
        validation_summary={"status": "checks_passed", "error_count": 0, "warning_count": 0},
        database_path=path,
    )
    invalidated = get_document(approved["document_id"], path)
    assert invalidated["status"] == "Needs Review"
    with pytest.raises(ExportNotAllowedError):
        create_excel_workbook(approved["document_id"], path)


def test_direct_approval_revalidates_current_reviewed_values(tmp_path: Path) -> None:
    path = tmp_path / "docuflow.db"
    document = _create(path, status="Awaiting Approval")
    approver_id, authorization = _seed_test_approver(path)
    invalid_data = dict(
        document["current_revision"]["reviewed_data"],
        supplier_name="Delivery Address: Bengaluru, Karnataka, India",
        delivery_address="Bengaluru, Karnataka, India",
    )
    saved = save_document_review(
        document_id=document["document_id"],
        expected_revision_id=document["current_revision_id"],
        original_ai_extraction=document["original_ai_extraction"],
        reviewed_data=invalid_data,
        validation_summary={
            "status": "checks_passed",
            "error_count": 0,
            "warning_count": 0,
        },
        reviewer_user_id=approver_id,
        database_path=path,
    )

    with pytest.raises(ApprovalError, match="delivery address"):
        approve_document(
            document_id=document["document_id"],
            revision_id=saved["revision_id"],
            employee_name="Fictional Export Approver",
            validation_summary={"error_count": 0, "warning_count": 0},
            employee_confirmed=True,
            warnings_acknowledged=True,
            approved_by_user_id=approver_id,
            authorization=authorization,
            database_path=path,
        )


def test_export_revalidates_legacy_approved_data(tmp_path: Path) -> None:
    path = tmp_path / "docuflow.db"
    document = _create(path, status="Approved")
    invalid_data = dict(
        document["current_revision"]["reviewed_data"],
        supplier_name="Delivery Address: Bengaluru, Karnataka, India",
        delivery_address="Bengaluru, Karnataka, India",
    )
    serialized = json.dumps(invalid_data, sort_keys=True, separators=(",", ":"))
    with sqlite3.connect(path) as connection:
        connection.execute(
            "UPDATE document_revisions SET reviewed_data_json = ? WHERE revision_id = ?",
            (serialized, document["current_revision_id"]),
        )
        connection.execute(
            "UPDATE documents SET approved_revision_json = ? WHERE document_id = ?",
            (serialized, document["document_id"]),
        )

    with pytest.raises(ExportNotAllowedError, match="delivery address"):
        create_excel_workbook(document["document_id"], path)
