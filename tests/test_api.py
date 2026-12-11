from __future__ import annotations

import base64
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
import sqlite3
import time
import uuid

import pymupdf
import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from openpyxl import load_workbook

from backend.main import app
from backend.security import create_user, get_current_user, hash_password
from modules.ai_engine import (
    ExtractionResult,
    OllamaError,
    PurchaseOrder,
    PurchaseOrderLineItem,
)
from modules.benchmark import load_expected_extractions
from modules.database import get_database_path, initialize_database


PASSWORD = "FictionalSecure123"


@pytest.fixture(autouse=True)
def legacy_client_authentication():
    initialize_database()
    user_id = "legacy-api-test-user"
    now = "2026-01-01T00:00:00+00:00"
    with sqlite3.connect(get_database_path()) as connection:
        connection.execute(
            """
            INSERT INTO users (
                user_id, full_name, email, password_hash, role, organization_id,
                department, designation, status, must_change_password, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'client', 'legacy-org', '', '', 'active', 0, ?, ?)
            """,
            (
                user_id,
                "Test Client",
                "client@example.test",
                hash_password(PASSWORD),
                now,
                now,
            ),
        )

    def authenticated_test_user(request: Request) -> dict:
        user = {
            "user_id": user_id,
            "full_name": "Test Client",
            "email": "client@example.test",
            "role": "client",
            "organization_id": "legacy-org",
            "organization_name": "Legacy records",
            "employee_id": None,
            "last_login": None,
            "session_id": None,
        }
        request.state.user = user
        return user

    app.dependency_overrides[get_current_user] = authenticated_test_user
    yield
    app.dependency_overrides.pop(get_current_user, None)


def _authenticate_as_legacy_manager() -> None:
    manager_id = "legacy-api-test-manager"
    now = "2026-01-01T00:00:00+00:00"
    with sqlite3.connect(get_database_path()) as connection:
        connection.execute(
            """
            INSERT OR IGNORE INTO users (
                user_id, full_name, email, password_hash, role, access_role,
                organization_id, employee_id, department, designation,
                status, must_change_password, created_at, updated_at
            ) VALUES (
                ?, 'Test Manager', 'manager@example.test', ?, 'admin', 'manager',
                'legacy-org', 'MGR-TEST', '', '', 'active', 0, ?, ?
            )
            """,
            (manager_id, hash_password(PASSWORD), now, now),
        )
        connection.execute(
            "UPDATE users SET manager_user_id = ? WHERE user_id = ?",
            (manager_id, "legacy-api-test-user"),
        )

    def authenticated_test_manager(request: Request) -> dict:
        user = {
            "user_id": manager_id,
            "full_name": "Test Manager",
            "email": "manager@example.test",
            "role": "manager",
            "organization_id": "legacy-org",
            "organization_name": "Legacy records",
            "employee_id": "MGR-TEST",
            "last_login": None,
            "session_id": None,
        }
        request.state.user = user
        return user

    app.dependency_overrides[get_current_user] = authenticated_test_manager


def _authenticate_as_legacy_client() -> None:
    def authenticated_test_client(request: Request) -> dict:
        user = {
            "user_id": "legacy-api-test-user",
            "full_name": "Test Client",
            "email": "client@example.test",
            "role": "client",
            "organization_id": "legacy-org",
            "organization_name": "Legacy records",
            "employee_id": None,
            "last_login": None,
            "session_id": None,
        }
        request.state.user = user
        return user

    app.dependency_overrides[get_current_user] = authenticated_test_client


def _signature_data_url() -> str:
    image = Image.new("RGBA", (320, 90), (255, 255, 255, 0))
    ImageDraw.Draw(image).line((20, 65, 75, 35, 110, 63, 180, 22, 240, 56, 300, 30), fill=(20, 30, 50, 255), width=5)
    output = BytesIO()
    image.save(output, format="PNG")
    return f"data:image/png;base64,{base64.b64encode(output.getvalue()).decode('ascii')}"


def test_super_admin_can_save_and_read_personal_signature() -> None:
    account = create_user(
        full_name="Fictional Super Admin",
        email="signature-admin@example.test",
        password=PASSWORD,
        role="super_admin",
        organization_id=None,
    )
    previous_override = app.dependency_overrides[get_current_user]

    def authenticated_super_admin(request: Request) -> dict:
        user = {
            "user_id": account["user_id"],
            "full_name": "Fictional Super Admin",
            "email": "signature-admin@example.test",
            "role": "super_admin",
            "organization_id": None,
            "employee_id": None,
            "session_id": None,
        }
        request.state.user = user
        return user

    app.dependency_overrides[get_current_user] = authenticated_super_admin
    try:
        with TestClient(app) as client:
            saved = client.put(
                "/api/v1/auth/signature",
                json={"image_data": _signature_data_url()},
            )
            assert saved.status_code == 200
            assert saved.json()["data"]["image_data"].startswith("data:image/png;base64,")
            loaded = client.get("/api/v1/auth/signature")
            assert loaded.status_code == 200
            assert loaded.json()["data"] == saved.json()["data"]
    finally:
        app.dependency_overrides[get_current_user] = previous_override


def _pdf_bytes() -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Fictional purchase order test document")
    content = document.tobytes()
    document.close()
    return content


def _extraction() -> ExtractionResult:
    purchase_order = PurchaseOrder(
        purchase_order_number=f"API-{uuid.uuid4().hex[:12]}",
        purchase_order_date=(date.today() - timedelta(days=1)).isoformat(),
        buyer_customer_name="API Test Buyer",
        supplier_name="API Test Supplier",
        currency="USD",
        delivery_date=None,
        delivery_address=None,
        payment_terms=None,
        line_items=[
            PurchaseOrderLineItem(
                item_number="1",
                product_name="Fictional test item",
                quantity=2,
                unit_of_measurement="pcs",
                unit_price=10,
                line_amount=20,
            )
        ],
        subtotal=20,
        discount=None,
        tax=None,
        shipping_charges=None,
        grand_total=20,
    )
    return ExtractionResult(
        purchase_order=purchase_order,
        processing_seconds=0.01,
        model="mocked local test model",
    )


def _wait_for_status(client: TestClient, document_id: str, expected: str) -> dict:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/documents/{document_id}/status")
        assert response.status_code == 200
        payload = response.json()["data"]
        if payload["status"] == expected or payload["status"] == "failed":
            return payload
        time.sleep(0.01)
    raise AssertionError(f"Document did not reach {expected!r} in time.")


def test_health_system_and_paginated_dashboard() -> None:
    with TestClient(app) as client:
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        assert health.json()["data"]["database"] == "available"
        assert health.json()["data"]["runtime"]["project_virtualenv"] is True

        status = client.get("/api/v1/system/status")
        assert status.status_code == 200
        assert "model_available" in status.json()["data"]["ollama"]
        assert "sufficient_for_inference" in status.json()["data"]["memory"]

        assert client.get("/api/v1/dashboard/summary").status_code == 200
        assert client.get("/api/v1/dashboard/activity").json()["data"] == []
        assert client.get("/api/v1/dashboard/recent-documents").json()["data"] == []


def test_health_endpoint_does_not_run_ai_provider_checks(monkeypatch) -> None:
    def unexpected_ai_status():
        pytest.fail("The lightweight health endpoint must not query AI providers.")

    monkeypatch.setattr(
        "backend.routers.system.get_system_status",
        unexpected_ai_status,
    )
    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json()["data"]["status"] == "ok"


def test_restart_drain_only_allows_idle_loopback_supervisor(monkeypatch) -> None:
    from backend.routers.documents import processing_service
    from backend.services.restart_guard import restart_guard

    monkeypatch.setattr(
        "backend.routers.system.inference_lock_status",
        lambda: False,
    )
    monkeypatch.setattr(processing_service, "status_counts", lambda: {})
    restart_guard.cancel_drain()

    with TestClient(app, client=("127.0.0.1", 43123)) as client:
        browser_request = client.post(
            "/api/v1/health/prepare-restart",
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        assert browser_request.status_code == 404

        prepared = client.post("/api/v1/health/prepare-restart")
        assert prepared.status_code == 200
        assert prepared.json()["data"]["safe_to_restart"] is True
        assert client.get("/api/v1/health").status_code == 503

        canceled = client.post("/api/v1/health/cancel-restart")
        assert canceled.status_code == 200
        assert client.get("/api/v1/health").status_code == 200


def test_restart_drain_refuses_active_processing(monkeypatch) -> None:
    from backend.routers.documents import processing_service
    from backend.services.restart_guard import restart_guard

    monkeypatch.setattr(
        "backend.routers.system.inference_lock_status",
        lambda: False,
    )
    monkeypatch.setattr(
        processing_service,
        "status_counts",
        lambda: {"extracting": 1},
    )
    restart_guard.cancel_drain()

    with TestClient(app, client=("127.0.0.1", 43124)) as client:
        response = client.post("/api/v1/health/prepare-restart")
        assert response.status_code == 409
        assert client.get("/api/v1/health").status_code == 200


def test_restart_drain_refuses_active_sqlite_writer(monkeypatch) -> None:
    from backend.services.restart_guard import restart_guard

    monkeypatch.setattr(
        "backend.routers.system.inference_lock_status",
        lambda: False,
    )
    restart_guard.cancel_drain()
    with TestClient(app, client=("127.0.0.1", 43125)) as client:
        database_lock = sqlite3.connect(get_database_path(), timeout=0)
        database_lock.execute("BEGIN IMMEDIATE")
        try:
            response = client.post("/api/v1/health/prepare-restart")
            assert response.status_code == 409
            assert client.get("/api/v1/health").status_code == 200
        finally:
            database_lock.rollback()
            database_lock.close()
            restart_guard.cancel_drain()


def test_upload_cannot_authorize_gemini_without_organization_permission(
    monkeypatch,
) -> None:
    monkeypatch.setenv("GEMINI_BACKUP_ENABLED", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "fictional-test-key")
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/documents/upload",
            data={"external_processing_authorized": "true"},
            files={
                "file": (
                    "fictional-order.pdf",
                    _pdf_bytes(),
                    "application/pdf",
                )
            },
        )

    assert response.status_code == 403
    assert (
        response.json()["error"]["code"]
        == "external_processing_not_permitted"
    )


def test_upload_processing_review_approval_and_excel_export(monkeypatch) -> None:
    calls = 0

    def fake_extract(*args, **kwargs):
        nonlocal calls
        calls += 1
        return _extraction()

    monkeypatch.setattr(
        "backend.services.processing.extract_purchase_order",
        fake_extract,
    )
    with TestClient(app) as client:
        invalid_type = client.post(
            "/api/v1/documents/upload",
            files={"file": ("purchase-order.txt", b"not a PDF", "text/plain")},
        )
        assert invalid_type.status_code == 415
        invalid_pdf = client.post(
            "/api/v1/documents/upload",
            files={"file": ("purchase-order.pdf", b"not a PDF", "application/pdf")},
        )
        assert invalid_pdf.status_code == 422

        pdf_content = _pdf_bytes()
        upload = client.post(
            "/api/v1/documents/upload",
            data={"user_comment": "Fictional order needs a delivery-date check."},
            files={"file": ("fictional-order.pdf", pdf_content, "application/pdf")},
        )
        assert upload.status_code == 201
        document_id = upload.json()["data"]["document_id"]
        assert upload.json()["data"]["processing_started"] is True
        assert upload.json()["data"]["stage"] != "Uploaded"
        assert client.get(f"/api/v1/documents/{document_id}").json()["data"]["user_comment"] == "Fictional order needs a delivery-date check."

        first_process = client.post(f"/api/v1/documents/{document_id}/process")
        second_process = client.post(f"/api/v1/documents/{document_id}/process")
        assert first_process.status_code == 202
        assert second_process.status_code == 202
        assert (
            second_process.json()["data"]["already_processing"]
            or second_process.json()["data"]["already_processed"]
        )
        assert second_process.json()["data"]["processing_started"] is False
        status = _wait_for_status(client, document_id, "ready_for_review")
        assert status["stage"] == "Ready for review"
        assert status["stage_timings"]["pdf_reading_duration"] >= 0
        assert calls == 1

        details = client.get(f"/api/v1/documents/{document_id}")
        assert details.status_code == 200
        revision = details.json()["data"]["current_revision"]
        reviewed = revision["reviewed_data"]
        reviewed["supplier_name"] = "Corrected API Test Supplier"
        saved = client.patch(
            f"/api/v1/documents/{document_id}/review",
            json={
                "expected_revision_id": revision["revision_id"],
                "reviewed_data": reviewed,
            },
        )
        assert saved.status_code == 200
        assert saved.json()["data"]["status"] == "Awaiting Approval"
        current_revision = saved.json()["data"]["current_revision_id"]
        correction = client.post(
            f"/api/v1/documents/{document_id}/request-correction",
            json={
                "expected_revision_id": current_revision,
                "reason": "Please verify the delivery date against the signed purchase order.",
            },
        )
        assert correction.status_code == 200
        assert correction.json()["data"]["status"] == "Correction Required"
        resubmitted = client.patch(
            f"/api/v1/documents/{document_id}/review",
            json={
                "expected_revision_id": current_revision,
                "reviewed_data": correction.json()["data"]["current_revision"]["reviewed_data"],
            },
        )
        assert resubmitted.status_code == 200
        assert resubmitted.json()["data"]["status"] == "Awaiting Approval"
        corrections = client.get(
            f"/api/v1/documents/{document_id}/corrections"
        )
        assert corrections.status_code == 200
        assert any(
            item["field_name"] == "supplier_name"
            for item in corrections.json()["data"]
        )

        unapproved_export = client.get(
            f"/api/v1/documents/{document_id}/export"
        )
        assert unapproved_export.status_code == 409
        _authenticate_as_legacy_manager()
        signature = client.put(
            "/api/v1/auth/signature",
            json={"image_data": _signature_data_url()},
        )
        assert signature.status_code == 200
        approval = client.post(
            f"/api/v1/documents/{document_id}/approve",
            json={
                "employee_confirmed": True,
                "warnings_acknowledged": True,
                "expected_revision_id": current_revision,
                "authorization_method": "employee_signature",
                "signature_consent": True,
                "password": PASSWORD,
            },
        )
        assert approval.status_code == 200
        assert approval.json()["data"]["status"] == "Approved"
        assert approval.json()["data"]["authorization_status"] == "Authorized"
        assert client.get(
            f"/api/v1/documents/{document_id}/status"
        ).json()["data"]["stage"] == "Excel Ready"

        workbook = client.get(f"/api/v1/documents/{document_id}/export")
        assert workbook.status_code == 200
        assert workbook.content.startswith(b"PK")
        workbook_with_comment = client.get(
            f"/api/v1/documents/{document_id}/export?include_comment=true"
        )
        assert workbook_with_comment.status_code == 200
        audit = load_workbook(
            BytesIO(workbook_with_comment.content), read_only=True
        )["Validation and Audit"]
        audit_rows = list(audit.iter_rows(values_only=True))
        comment_row = next(
            row for row in audit_rows if row[0] == "User comment"
        )
        assert comment_row[1] == "Fictional order needs a delivery-date check."

        authorization_timestamp = "2026-12-10T00:00:00+00:00"
        with sqlite3.connect(get_database_path()) as connection:
            first_authorization_id = connection.execute(
                """
                SELECT authorization_id FROM document_authorizations
                WHERE document_id = ? AND status = 'authorized'
                """,
                (document_id,),
            ).fetchone()[0]
            connection.execute(
                """
                UPDATE document_authorizations
                SET authorization_id = ?, authorized_at = ?
                WHERE authorization_id = ?
                """,
                (
                    "ffffffff-ffff-ffff-ffff-ffffffffffff",
                    authorization_timestamp,
                    first_authorization_id,
                ),
            )
        monkeypatch.setattr(
            "modules.database._utc_now",
            lambda: authorization_timestamp,
        )

        approved_document = client.get(
            f"/api/v1/documents/{document_id}"
        ).json()["data"]
        second_review = approved_document["current_revision"]["reviewed_data"]
        second_review["payment_terms"] = "Updated after approval"
        reopened = client.patch(
            f"/api/v1/documents/{document_id}/review",
            json={
                "expected_revision_id": approved_document["current_revision_id"],
                "reviewed_data": second_review,
            },
        )
        assert reopened.status_code == 200
        assert reopened.json()["data"]["status"] == "Awaiting Approval"
        assert reopened.json()["data"]["revision_number"] == 2
        assert client.get(
            f"/api/v1/documents/{document_id}/export"
        ).status_code == 409
        reapproved = client.post(
            f"/api/v1/documents/{document_id}/approve",
            json={
                "employee_confirmed": True,
                "warnings_acknowledged": True,
                "expected_revision_id": reopened.json()["data"]["current_revision_id"],
                "authorization_method": "employee_signature",
                "signature_consent": True,
                "password": PASSWORD,
            },
        )
        assert reapproved.status_code == 200
        authorization_history = reapproved.json()["data"]["authorization_history"]
        assert [item["status"] for item in authorization_history] == [
            "revoked",
            "authorized",
        ]
        assert [item["revision_id"] for item in authorization_history] == [
            current_revision,
            reopened.json()["data"]["current_revision_id"],
        ]
        with sqlite3.connect(get_database_path()) as connection:
            authorizations = connection.execute(
                """
                SELECT authorization_id, revision_id, status, content_hash, authorized_at
                FROM document_authorizations
                WHERE document_id = ?
                ORDER BY rowid
                """,
                (document_id,),
            ).fetchall()
            assert len(authorizations) == 2
            assert authorizations[0][2] == "revoked"
            assert authorizations[1][2] == "authorized"
            assert authorizations[1][1] == reopened.json()["data"]["current_revision_id"]
            assert authorizations[0][3] != authorizations[1][3]
            assert authorizations[0][4] == authorizations[1][4]
            connection.execute(
                """
                UPDATE document_authorizations
                SET authorization_id = ?
                WHERE authorization_id = ?
                """,
                (
                    "00000000-0000-0000-0000-000000000000",
                    authorizations[1][0],
                ),
            )
        assert client.get(f"/api/v1/documents/{document_id}/export").status_code == 200

        _authenticate_as_legacy_client()
        duplicate_upload = client.post(
            "/api/v1/documents/upload",
            files={
                "file": (
                    "fictional-order.pdf",
                    pdf_content,
                    "application/pdf",
                )
            },
        )
        assert duplicate_upload.status_code == 409
        history = client.get(
            "/api/v1/documents",
            params={"search": "Corrected API Test Supplier", "page": 1},
        )
        assert history.status_code == 200
        assert history.json()["data"]["total"] == 1
        assert history.json()["data"]["items"][0]["status"] == "Approved"

    with TestClient(app) as restarted_client:
        persisted = restarted_client.get(f"/api/v1/documents/{document_id}")
        assert persisted.status_code == 200
        assert persisted.json()["data"]["status"] == "Approved"


@pytest.mark.parametrize(
    ("scenario", "should_block_approval"),
    [
        ("valid", False),
        ("incorrect_total", True),
        ("missing_supplier", True),
        ("supplier_is_delivery_address", True),
    ],
)
def test_unchanged_extraction_can_be_confirmed_and_saved(
    monkeypatch,
    scenario: str,
    should_block_approval: bool,
) -> None:
    purchase_order = _extraction().purchase_order.model_dump(mode="python")
    if scenario == "incorrect_total":
        purchase_order["discount"] = 0
        purchase_order["tax"] = 0
        purchase_order["shipping_charges"] = 0
        purchase_order["grand_total"] = 99
    elif scenario == "missing_supplier":
        purchase_order["supplier_name"] = None
    elif scenario == "supplier_is_delivery_address":
        purchase_order["supplier_name"] = "Delivery Address: Fictional City"
        purchase_order["delivery_address"] = "Fictional City"

    monkeypatch.setattr(
        "backend.services.processing.extract_purchase_order",
        lambda *args, **kwargs: ExtractionResult(
            purchase_order=PurchaseOrder.model_validate(purchase_order),
            processing_seconds=0.01,
            model="mocked local test model",
        ),
    )
    with TestClient(app) as client:
        upload = client.post(
            "/api/v1/documents/upload",
            files={
                "file": (
                    f"{scenario}.pdf",
                    _pdf_bytes(),
                    "application/pdf",
                )
            },
        )
        assert upload.status_code == 201
        document_id = upload.json()["data"]["document_id"]
        assert client.post(f"/api/v1/documents/{document_id}/process").status_code == 202
        assert _wait_for_status(client, document_id, "ready_for_review")["status"] == "ready_for_review"

        before = client.get(f"/api/v1/documents/{document_id}").json()["data"]
        revision_id = before["current_revision_id"]
        unchanged_review = before["current_revision"]["reviewed_data"]
        saved = client.patch(
            f"/api/v1/documents/{document_id}/review",
            json={
                "expected_revision_id": revision_id,
                "reviewed_data": unchanged_review,
            },
        )
        assert saved.status_code == 200
        saved_document = saved.json()["data"]
        assert saved_document["status"] == (
            "Correction Required" if should_block_approval else "Awaiting Approval"
        )
        assert saved_document["current_revision_id"] == revision_id
        assert saved_document["reviewed_by_user_id"] == "legacy-api-test-user"
        validation = saved_document["current_revision"]["validation_summary"]

        if should_block_approval:
            assert validation["status"] == "blocked"
            assert validation["error_count"] > 0
            _authenticate_as_legacy_manager()
            approval = client.post(
                f"/api/v1/documents/{document_id}/approve",
                json={
                    "employee_confirmed": True,
                    "warnings_acknowledged": True,
                    "expected_revision_id": revision_id,
                    "authorization_method": "employee_signature",
                    "signature_consent": True,
                    "password": PASSWORD,
                },
            )
            assert approval.status_code == 409
            assert approval.json()["error"]["code"] == "financial_validation_required"
            assert client.get(
                f"/api/v1/documents/{document_id}/export"
            ).status_code == 409
            return

        assert validation["status"] == "checks_passed"
        assert validation["error_count"] == 0
        assert validation["warning_count"] == 0
        _authenticate_as_legacy_manager()
        assert client.put(
            "/api/v1/auth/signature",
            json={"image_data": _signature_data_url()},
        ).status_code == 200
        approval = client.post(
            f"/api/v1/documents/{document_id}/approve",
            json={
                "employee_confirmed": True,
                "warnings_acknowledged": True,
                "expected_revision_id": revision_id,
                "authorization_method": "employee_signature",
                "signature_consent": True,
                "password": PASSWORD,
            },
        )
        assert approval.status_code == 200
        assert approval.json()["data"]["authorization_status"] == "Authorized"
        assert client.get(
            f"/api/v1/documents/{document_id}/export"
        ).status_code == 200


def test_officer_can_save_unchanged_review_but_cannot_approve(monkeypatch) -> None:
    monkeypatch.setattr(
        "backend.services.processing.extract_purchase_order",
        lambda *args, **kwargs: _extraction(),
    )
    with TestClient(app) as client:
        upload = client.post(
            "/api/v1/documents/upload",
            files={
                "file": (
                    "officer-review.pdf",
                    _pdf_bytes(),
                    "application/pdf",
                )
            },
        )
        assert upload.status_code == 201
        document_id = upload.json()["data"]["document_id"]
        assert client.post(f"/api/v1/documents/{document_id}/process").status_code == 202
        assert _wait_for_status(client, document_id, "ready_for_review")["status"] == "ready_for_review"
        document = client.get(f"/api/v1/documents/{document_id}").json()["data"]

        def authenticated_officer(request: Request) -> dict:
            user = {
                "user_id": "legacy-api-test-user",
                "full_name": "Test Officer",
                "email": "client@example.test",
                "role": "officer",
                "organization_id": "legacy-org",
                "employee_id": None,
                "session_id": None,
            }
            request.state.user = user
            return user

        app.dependency_overrides[get_current_user] = authenticated_officer
        try:
            saved = client.patch(
                f"/api/v1/documents/{document_id}/review",
                json={
                    "expected_revision_id": document["current_revision_id"],
                    "reviewed_data": document["current_revision"]["reviewed_data"],
                },
            )
            approval = client.post(
                f"/api/v1/documents/{document_id}/approve",
                json={
                    "employee_confirmed": True,
                    "warnings_acknowledged": True,
                    "expected_revision_id": document["current_revision_id"],
                    "authorization_method": "employee_signature",
                    "signature_consent": True,
                    "password": PASSWORD,
                },
            )
        finally:
            app.dependency_overrides.pop(get_current_user, None)

    assert saved.status_code == 200
    assert saved.json()["data"]["status"] == "Awaiting Approval"
    assert approval.status_code == 403
    assert approval.json()["error"]["code"] == "approval_role_required"


def test_legacy_client_cannot_approve_documents(monkeypatch) -> None:
    monkeypatch.setattr(
        "backend.services.processing.extract_purchase_order",
        lambda *args, **kwargs: _extraction(),
    )
    with TestClient(app) as client:
        upload = client.post(
            "/api/v1/documents/upload",
            files={"file": ("client-review.pdf", _pdf_bytes(), "application/pdf")},
        )
        assert upload.status_code == 201
        document_id = upload.json()["data"]["document_id"]
        assert client.post(f"/api/v1/documents/{document_id}/process").status_code == 202
        _wait_for_status(client, document_id, "ready_for_review")
        document = client.get(f"/api/v1/documents/{document_id}").json()["data"]
        saved = client.patch(
            f"/api/v1/documents/{document_id}/review",
            json={
                "expected_revision_id": document["current_revision_id"],
                "reviewed_data": document["current_revision"]["reviewed_data"],
            },
        )
        assert saved.status_code == 200
        approval = client.post(
            f"/api/v1/documents/{document_id}/approve",
            json={
                "employee_confirmed": True,
                "warnings_acknowledged": True,
                "expected_revision_id": saved.json()["data"]["current_revision_id"],
                "authorization_method": "employee_signature",
                "signature_consent": True,
                "password": PASSWORD,
            },
        )
    assert approval.status_code == 403
    assert approval.json()["error"]["code"] == "approval_role_required"


@pytest.mark.parametrize(
    "failure_message",
    [
        "The local AI request timed out.",
        "Your computer does not currently have enough available memory to process this document.",
    ],
)
def test_processing_failure_retains_upload_and_allows_retry(
    monkeypatch,
    failure_message: str,
) -> None:
    attempts = 0

    def flaky_extract(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OllamaError(failure_message, partial_purchase_order=_extraction().purchase_order)
        return _extraction()

    monkeypatch.setattr(
        "backend.services.processing.extract_purchase_order",
        flaky_extract,
    )
    with TestClient(app) as client:
        upload = client.post(
            "/api/v1/documents/upload",
            files={"file": ("retry-order.pdf", _pdf_bytes(), "application/pdf")},
        )
        assert upload.status_code == 201
        document_id = upload.json()["data"]["document_id"]
        failed = _wait_for_status(client, document_id, "failed")
        assert failure_message in failed["error"]
        assert failed["extraction_data"] is not None
        assert failed["document"] is not None
        assert failed["document"]["status"] == "Needs Review"
        assert client.get(f"/api/v1/documents/{document_id}/preview").status_code == 200

        retry = client.post(f"/api/v1/documents/{document_id}/process")
        assert retry.status_code == 202
        recovered = _wait_for_status(client, document_id, "ready_for_review")
        assert recovered["status"] == "ready_for_review"
        assert attempts == 2


def test_rejection_is_persisted_and_blocks_excel_export(monkeypatch) -> None:
    monkeypatch.setattr(
        "backend.services.processing.extract_purchase_order",
        lambda *args, **kwargs: _extraction(),
    )
    with TestClient(app) as client:
        upload = client.post(
            "/api/v1/documents/upload",
            files={"file": ("rejected-order.pdf", _pdf_bytes(), "application/pdf")},
        )
        document_id = upload.json()["data"]["document_id"]
        client.post(f"/api/v1/documents/{document_id}/process")
        _wait_for_status(client, document_id, "ready_for_review")
        document = client.get(f"/api/v1/documents/{document_id}").json()["data"]
        rejected = client.post(
            f"/api/v1/documents/{document_id}/reject",
            json={
                "employee_name": "API Test Reviewer",
                "reason": "Fictional test rejection",
                "expected_revision_id": document["current_revision_id"],
            },
        )
        assert rejected.status_code == 200
        assert rejected.json()["data"]["status"] == "Rejected"
        rejected_details = client.get(
            f"/api/v1/documents/{document_id}"
        ).json()["data"]
        assert rejected_details["rejection_reason"] == "Fictional test rejection"
        export = client.get(f"/api/v1/documents/{document_id}/export")
        assert export.status_code == 409


def test_benchmark_routes_require_a_valid_pair_for_projection() -> None:
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/benchmarks/projection",
            json={
                "documents_per_day": 10,
                "working_days_per_month": 20,
                "employee_hourly_cost_inr": 500,
            },
        )
        assert response.status_code == 200
        assert response.json()["data"]["available"] is False
        assert response.json()["data"]["projection"] is None

        samples = client.get("/api/v1/benchmarks/samples")
        assert samples.status_code == 200
        assert isinstance(samples.json()["data"], list)
        assert client.get("/api/v1/benchmarks/runs").status_code == 200


def test_benchmark_manual_ai_pair_and_projection(monkeypatch) -> None:
    expected = load_expected_extractions()["po_01_standard.pdf"]
    monkeypatch.setattr(
        "backend.services.processing.extract_purchase_order",
        lambda *args, **kwargs: ExtractionResult(
            purchase_order=PurchaseOrder.model_validate(expected),
            processing_seconds=0.01,
            model="mocked local test model",
        ),
    )
    with TestClient(app) as client:
        manual = client.post(
            "/api/v1/benchmarks/manual",
            json={
                "action": "record",
                "sample_document_reference": "po_01_standard.pdf",
                "duration_seconds": 229.5,
                "time_basis": "elapsed_wall_clock",
            },
        )
        assert manual.status_code == 200
        manual_run = manual.json()["data"]

        ai_start = client.post(
            "/api/v1/benchmarks/ai",
            json={
                "action": "start",
                "sample_document_reference": "po_01_standard.pdf",
            },
        )
        assert ai_start.status_code == 200
        ai_run = ai_start.json()["data"]

        sample_path = (
            Path(__file__).resolve().parents[1]
            / "sample_data"
            / "po_01_standard.pdf"
        )
        upload = client.post(
            "/api/v1/documents/upload",
            data={"benchmark_run_id": ai_run["run_id"]},
            files={
                "file": (
                    "po_01_standard.pdf",
                    sample_path.read_bytes(),
                    "application/pdf",
                )
            },
        )
        assert upload.status_code == 201
        document_id = upload.json()["data"]["document_id"]
        assert client.post(f"/api/v1/documents/{document_id}/process").status_code == 202
        status = _wait_for_status(client, document_id, "ready_for_review")
        assert status["model"] == "mocked local test model"

        document = client.get(f"/api/v1/documents/{document_id}").json()["data"]
        reviewed = document["current_revision"]["reviewed_data"]
        saved = client.patch(
            f"/api/v1/documents/{document_id}/review",
            json={
                "expected_revision_id": document["current_revision_id"],
                "reviewed_data": reviewed,
            },
        )
        assert saved.status_code == 200
        _authenticate_as_legacy_manager()
        signature = client.put(
            "/api/v1/auth/signature",
            json={"image_data": _signature_data_url()},
        )
        assert signature.status_code == 200
        approval = client.post(
            f"/api/v1/documents/{document_id}/approve",
            json={
                "employee_confirmed": True,
                "warnings_acknowledged": True,
                "expected_revision_id": document["current_revision_id"],
                "authorization_method": "employee_signature",
                "signature_consent": True,
                "password": PASSWORD,
            },
        )
        assert approval.status_code == 200
        export = client.get(f"/api/v1/documents/{document_id}/export")
        assert export.status_code == 200

        _authenticate_as_legacy_client()
        completed = client.post(
            "/api/v1/benchmarks/ai",
            json={
                "action": "complete",
                "run_id": ai_run["run_id"],
                "document_id": document_id,
            },
        )
        assert completed.status_code == 200
        assert completed.json()["data"]["status"] == "completed"
        pair = client.post(
            "/api/v1/benchmarks/pair",
            json={
                "manual_run_id": manual_run["run_id"],
                "ai_run_id": ai_run["run_id"],
                "output_requirements_confirmed": True,
            },
        )
        assert pair.status_code == 200, pair.text
        assert pair.json()["data"]["manual_duration_seconds"] == 229.5
        assert client.get("/api/v1/benchmarks/report").content.startswith(b"PK")

        projection = client.post(
            "/api/v1/benchmarks/projection",
            json={
                "documents_per_day": 10,
                "working_days_per_month": 20,
                "employee_hourly_cost_inr": 500,
            },
        )
        assert projection.status_code == 200
        assert projection.json()["data"]["available"] is True
        assert projection.json()["data"]["paired_run_count"] == 1
