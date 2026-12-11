import sqlite3
import time
from decimal import Decimal
from pathlib import Path

import pytest

from modules.database import (
    ApprovalError,
    DuplicateDocumentError,
    StaleRevisionError,
    approve_document,
    backup_database,
    check_database_connection,
    create_document_record,
    find_business_duplicate,
    find_document_by_hash,
    get_activity_history,
    get_correction_history,
    get_document,
    get_metrics,
    initialize_database,
    list_documents,
    reject_document,
    restore_database,
    save_document_review,
)


def _review_data(po_number: str = "PO-410", total: str = "8.00") -> dict:
    first_line_amount = Decimal(total) - Decimal("3.00")
    return {
        "purchase_order_number": po_number,
        "purchase_order_date": "2026-04-12",
        "buyer_customer_name": "Fictional Retail",
        "supplier_name": "Example Goods",
        "currency": "USD",
        "delivery_date": "2026-05-01",
        "delivery_address": "10 Fiction Lane",
        "payment_terms": "Net 30",
        "line_items": [
            {
                "item_number": "1",
                "product_description": "Fictional blue widget",
                "quantity": "1",
                "unit_of_measurement": "pcs",
                "unit_price": f"{first_line_amount:.2f}",
                "line_amount": f"{first_line_amount:.2f}",
            },
            {
                "item_number": "2",
                "product_description": "Fictional replacement caps",
                "quantity": "3",
                "unit_of_measurement": "boxes",
                "unit_price": "1.00",
                "line_amount": "3.00",
            },
        ],
        "subtotal": total,
        "discount": "0",
        "tax": "0",
        "shipping_charges": "0",
        "grand_total": total,
    }


def test_database_connectivity_probe_is_read_only_and_does_not_create_database(
    tmp_path: Path,
) -> None:
    path = tmp_path / "health-check.db"

    with pytest.raises(sqlite3.OperationalError):
        check_database_connection(path)
    assert not path.exists()

    initialize_database(path)
    modified_before = path.stat().st_mtime_ns
    check_database_connection(path)
    assert path.stat().st_mtime_ns == modified_before


def test_database_connectivity_probe_remains_available_during_write_transaction(
    tmp_path: Path,
) -> None:
    path = tmp_path / "write-transaction-health-check.db"
    initialize_database(path)
    blocker = sqlite3.connect(path)
    blocker.execute("BEGIN EXCLUSIVE")
    try:
        started = time.monotonic()
        check_database_connection(path)
        assert time.monotonic() - started < 1
    finally:
        blocker.rollback()
        blocker.close()


def _create_document(
    database_path: Path,
    *,
    document_id: str = "document-1",
    revision_id: str = "revision-1",
    document_hash: str = "a" * 64,
    po_number: str = "PO-410",
    parent_document_id: str | None = None,
) -> dict:
    data = _review_data(po_number)
    return create_document_record(
        document_id=document_id,
        revision_id=revision_id,
        document_name=f"{document_id}.pdf",
        document_hash=document_hash,
        original_ai_extraction=data,
        reviewed_data=data,
        validation_summary={"status": "checks_passed", "error_count": 0, "warning_count": 0},
        timings={
            "pdf_reading_duration": 0.1,
            "ai_extraction_duration": 1.25,
            "review_elapsed_duration": 0.0,
            "total_workflow_duration": 1.35,
        },
        parent_document_id=parent_document_id,
        database_path=database_path,
    )


def _seed_test_approver(database_path: Path) -> dict:
    initialize_database(database_path)
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO users (
                user_id, full_name, email, password_hash, role, access_role,
                organization_id, department, designation, status,
                must_change_password, created_at, updated_at
            ) VALUES (
                'test-approver', 'Fictional Approver',
                'approver@fictional.test', 'not-used', 'admin', NULL,
                NULL, '', '', 'active', 0,
                '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00'
            )
            """
        )
    return {
        "approved_by_user_id": "test-approver",
        "authorization": {
            "method": "company_seal",
            "signature_consent": True,
            "seal_data": b"fictional-seal",
            "seal_mime_type": "image/png",
            "authorized_by_user_id": "test-approver",
            "authorized_by_name": "Fictional Approver",
            "authorized_by_role": "admin",
        },
    }


def test_new_database_contains_no_fabricated_documents(tmp_path: Path) -> None:
    database_path = tmp_path / "docuflow.db"

    initialize_database(database_path)

    assert list_documents(database_path).empty


def test_safe_migration_preserves_legacy_rows_and_normalizes_status(tmp_path: Path) -> None:
    database_path = tmp_path / "legacy.db"
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """
            CREATE TABLE documents (
                id INTEGER PRIMARY KEY,
                document_name TEXT NOT NULL,
                purchase_order_number TEXT,
                customer TEXT,
                processed_at TEXT,
                status TEXT
            )
            """
        )
        connection.execute(
            """
            INSERT INTO documents
                (document_name, purchase_order_number, customer, processed_at, status)
            VALUES ('old.pdf', 'PO-OLD', 'Fictional Buyer', '2026-01-02T03:04:05', 'Deferred')
            """
        )

    initialize_database(database_path)
    record = list_documents(database_path).iloc[0]
    activities = get_activity_history("legacy-1", database_path)

    assert record["document_name"] == "old.pdf"
    assert record["status"] == "Needs Review"
    assert activities[0]["event_type"] == "legacy_status_migrated"


def test_document_and_line_items_persist_after_reopening_database(tmp_path: Path) -> None:
    database_path = tmp_path / "docuflow.db"
    _create_document(database_path)

    initialize_database(database_path)
    saved = get_document("document-1", database_path)

    assert saved is not None
    assert saved["current_revision"]["reviewed_data"]["purchase_order_number"] == "PO-410"
    assert len(saved["current_revision"]["line_items"]) == 2
    assert saved["current_revision"]["line_items"][1]["product_description"] == "Fictional replacement caps"
    assert saved["supplier_name"] == "Example Goods"
    assert saved["ai_extraction_duration"] == pytest.approx(1.25)


def test_exact_file_and_business_duplicates_are_detected_without_overwrite(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "docuflow.db"
    _create_document(database_path)

    existing = find_document_by_hash("a" * 64, database_path)
    assert existing is not None
    assert existing["document_id"] == "document-1"
    with pytest.raises(DuplicateDocumentError):
        _create_document(
            database_path,
            document_id="duplicate-file",
            revision_id="duplicate-revision",
        )

    business_match = find_business_duplicate(
        " po 410 ",
        "FICTIONAL-RETAIL",
        database_path=database_path,
    )
    assert business_match is not None
    assert business_match["document_id"] == "document-1"

    revised = _create_document(
        database_path,
        document_id="document-2",
        revision_id="revision-2",
        document_hash="b" * 64,
        po_number="PO-410",
        parent_document_id="document-1",
    )
    assert revised["parent_document_id"] == "document-1"
    assert len(list_documents(database_path)) == 2


def test_corrections_and_approval_invalidation_are_persistent(tmp_path: Path) -> None:
    database_path = tmp_path / "docuflow.db"
    approver = _seed_test_approver(database_path)
    source = _create_document(database_path)
    first_revision = source["current_revision_id"]
    corrected = _review_data(total="9.00")
    correction = {
        "field_name": "grand_total",
        "original_value": "8.00",
        "corrected_value": "9.00",
        "timestamp": "2026-12-09T10:00:00+00:00",
        "line_number": None,
    }
    save_document_review(
        document_id="document-1",
        expected_revision_id=first_revision,
        original_ai_extraction=source["original_ai_extraction"],
        reviewed_data=corrected,
        validation_summary={"status": "checks_passed", "error_count": 0, "warning_count": 0},
        corrections=[correction],
        reviewer_user_id=approver["approved_by_user_id"],
        database_path=database_path,
    )
    approve_document(
        document_id="document-1",
        revision_id=first_revision,
        employee_name="Fictional Reviewer",
        validation_summary={"error_count": 0, "warning_count": 0},
        employee_confirmed=True,
        warnings_acknowledged=True,
        approved_by_user_id=approver["approved_by_user_id"],
        authorization=approver["authorization"],
        database_path=database_path,
    )

    edited = dict(corrected, purchase_order_number="PO-410-REV")
    result = save_document_review(
        document_id="document-1",
        expected_revision_id=first_revision,
        original_ai_extraction=source["original_ai_extraction"],
        reviewed_data=edited,
        validation_summary={"status": "checks_passed", "error_count": 0, "warning_count": 0},
        corrections=[
            {
                "field_name": "purchase_order_number",
                "original_value": "PO-410",
                "corrected_value": "PO-410-REV",
                "timestamp": "2026-12-09T10:01:00+00:00",
                "line_number": None,
            },
        ],
        database_path=database_path,
    )
    saved = get_document("document-1", database_path)

    assert result["revision_created"] is True
    assert result["revision_number"] == 2
    assert saved["status"] == "Needs Review"
    assert saved["approved_revision_id"] is None
    assert saved["current_revision_id"] != first_revision
    assert saved["approved_revision"] == {}
    assert [item["status"] for item in saved["revisions"]] == ["Approved", "Needs Review"]
    correction_history = get_correction_history("document-1", database_path)
    assert len(correction_history) == 2
    assert {
        item["field_name"]: (item["original_value"], item["corrected_value"])
        for item in correction_history
    } == {
        "grand_total": ("8.00", "9.00"),
        "purchase_order_number": ("PO-410", "PO-410-REV"),
    }
    assert any(item["event_type"] == "approval_invalidated" for item in saved["activities"])


def test_unconfirmed_edit_invalidates_a_saved_review(tmp_path: Path) -> None:
    database_path = tmp_path / "docuflow.db"
    approver = _seed_test_approver(database_path)
    record = _create_document(database_path)
    data = record["current_revision"]["reviewed_data"]
    reviewed = save_document_review(
        document_id="document-1",
        expected_revision_id=record["current_revision_id"],
        original_ai_extraction=record["original_ai_extraction"],
        reviewed_data=data,
        validation_summary={"status": "checks_passed", "error_count": 0, "warning_count": 0},
        reviewer_user_id=approver["approved_by_user_id"],
        database_path=database_path,
    )
    assert reviewed["status"] == "Awaiting Approval"

    changed_data = dict(data)
    changed_data["payment_terms"] = "Updated after review"
    draft = save_document_review(
        document_id="document-1",
        expected_revision_id=reviewed["revision_id"],
        original_ai_extraction=record["original_ai_extraction"],
        reviewed_data=changed_data,
        validation_summary={"status": "checks_passed", "error_count": 0, "warning_count": 0},
        database_path=database_path,
    )

    assert draft["status"] == "Needs Review"
    unreviewed_document = get_document("document-1", database_path)
    assert unreviewed_document["reviewed_by_user_id"] is None
    with pytest.raises(ApprovalError, match="A human review must be saved"):
        approve_document(
            document_id="document-1",
            revision_id=draft["revision_id"],
            employee_name="Fictional Approver",
            validation_summary={"error_count": 0, "warning_count": 0},
            employee_confirmed=True,
            warnings_acknowledged=True,
            approved_by_user_id=approver["approved_by_user_id"],
            authorization=approver["authorization"],
            database_path=database_path,
        )


def test_approval_requires_persisted_validation_and_reviewer_confirmation(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "docuflow.db"
    record = _create_document(database_path)
    with pytest.raises(ApprovalError):
        approve_document(
            document_id="document-1",
            revision_id=record["current_revision_id"],
            employee_name="Fictional Reviewer",
            validation_summary={"error_count": 1, "warning_count": 0},
            employee_confirmed=True,
            warnings_acknowledged=True,
            database_path=database_path,
        )
    with pytest.raises(ApprovalError, match="Authenticated authorization"):
        approve_document(
            document_id="document-1",
            revision_id=record["current_revision_id"],
            employee_name="Fictional Reviewer",
            validation_summary={"error_count": 0, "warning_count": 0},
            employee_confirmed=True,
            warnings_acknowledged=True,
            database_path=database_path,
        )
    with pytest.raises(ApprovalError):
        approve_document(
            document_id="document-1",
            revision_id=record["current_revision_id"],
            employee_name="",
            validation_summary={"error_count": 0, "warning_count": 0},
            employee_confirmed=True,
            warnings_acknowledged=True,
            database_path=database_path,
        )


def test_company_seal_authorization_requires_explicit_consent(tmp_path: Path) -> None:
    database_path = tmp_path / "docuflow.db"
    approver = _seed_test_approver(database_path)
    record = _create_document(database_path)
    save_document_review(
        document_id="document-1",
        expected_revision_id=record["current_revision_id"],
        original_ai_extraction=record["original_ai_extraction"],
        reviewed_data=record["current_revision"]["reviewed_data"],
        validation_summary={"status": "checks_passed", "error_count": 0, "warning_count": 0},
        reviewer_user_id=approver["approved_by_user_id"],
        database_path=database_path,
    )
    authorization = dict(approver["authorization"], signature_consent=False)

    with pytest.raises(ApprovalError, match="Explicit consent"):
        approve_document(
            document_id="document-1",
            revision_id=record["current_revision_id"],
            employee_name="Fictional Approver",
            validation_summary={"error_count": 0, "warning_count": 0},
            employee_confirmed=True,
            warnings_acknowledged=True,
            approved_by_user_id=approver["approved_by_user_id"],
            authorization=authorization,
            database_path=database_path,
        )


def test_rejection_persists_and_cannot_be_approved_or_exported(tmp_path: Path) -> None:
    database_path = tmp_path / "docuflow.db"
    record = _create_document(database_path)
    reject_document(
        document_id="document-1",
        revision_id=record["current_revision_id"],
        employee_name="Fictional Reviewer",
        reason="Fixture is for a rejection test.",
        database_path=database_path,
    )

    saved = get_document("document-1", database_path)
    assert saved["status"] == "Rejected"
    assert any(item["event_type"] == "rejected" for item in saved["activities"])
    with pytest.raises(ApprovalError):
        approve_document(
            document_id="document-1",
            revision_id=record["current_revision_id"],
            employee_name="Fictional Reviewer",
            validation_summary={"error_count": 0, "warning_count": 0},
            employee_confirmed=True,
            warnings_acknowledged=True,
            database_path=database_path,
        )


def test_stale_revision_is_rejected_and_failed_review_rolls_back(tmp_path: Path) -> None:
    database_path = tmp_path / "docuflow.db"
    source = _create_document(database_path)
    invalid = _review_data()
    invalid["line_items"] = [42]

    with pytest.raises(ValueError):
        save_document_review(
            document_id="document-1",
            expected_revision_id=source["current_revision_id"],
            original_ai_extraction=source["original_ai_extraction"],
            reviewed_data=invalid,
            validation_summary={"error_count": 0, "warning_count": 0},
            database_path=database_path,
        )
    after_rollback = get_document("document-1", database_path)
    assert after_rollback["current_revision"]["reviewed_data"]["grand_total"] == "8.00"
    assert len(after_rollback["current_revision"]["line_items"]) == 2

    newer = _review_data("PO-410-NEW")
    save_document_review(
        document_id="document-1",
        expected_revision_id=source["current_revision_id"],
        original_ai_extraction=source["original_ai_extraction"],
        reviewed_data=newer,
        validation_summary={"error_count": 0, "warning_count": 0},
        database_path=database_path,
    )
    with pytest.raises(StaleRevisionError):
        save_document_review(
            document_id="document-1",
            expected_revision_id="stale-revision",
            original_ai_extraction=source["original_ai_extraction"],
            reviewed_data=newer,
            validation_summary={"error_count": 0, "warning_count": 0},
            database_path=database_path,
        )


def test_metrics_use_saved_records_and_database_backup_is_reopenable(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "docuflow.db"
    approver = _seed_test_approver(database_path)
    record = _create_document(database_path)
    save_document_review(
        document_id="document-1",
        expected_revision_id=record["current_revision_id"],
        original_ai_extraction=record["original_ai_extraction"],
        reviewed_data=record["current_revision"]["reviewed_data"],
        validation_summary={"status": "checks_passed", "error_count": 0, "warning_count": 0},
        reviewer_user_id=approver["approved_by_user_id"],
        database_path=database_path,
    )
    approve_document(
        document_id="document-1",
        revision_id=record["current_revision_id"],
        employee_name="Fictional Reviewer",
        validation_summary={"error_count": 0, "warning_count": 0},
        employee_confirmed=True,
        warnings_acknowledged=True,
        approved_by_user_id=approver["approved_by_user_id"],
        authorization=approver["authorization"],
        database_path=database_path,
    )
    metrics = get_metrics(database_path)
    backup_path = backup_database(tmp_path / "backup" / "docuflow.db", database_path)
    restored_path = restore_database(
        backup_path,
        tmp_path / "restored" / "docuflow.db",
    )

    assert metrics["documents_processed"] == 1
    assert metrics["approved_documents"] == 1
    assert metrics["average_ai_extraction_duration"] == pytest.approx(1.25)
    assert get_document("document-1", backup_path)["status"] == "Approved"
    assert get_document("document-1", restored_path)["status"] == "Approved"
