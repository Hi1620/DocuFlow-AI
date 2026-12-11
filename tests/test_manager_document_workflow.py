from __future__ import annotations

import base64
from datetime import date, timedelta
from hashlib import sha256
from io import BytesIO
import time
import uuid

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
import pymupdf

from backend.main import app
from backend.security import create_organization, create_user
from modules.ai_engine import (
    ExtractionResult,
    PurchaseOrder,
    PurchaseOrderLineItem,
)
from modules.database import (
    create_document_record,
    get_database_path,
    get_document,
    get_document_events,
    save_document_review,
)


PASSWORD = "FictionalSecure123"


def _sign_in(client: TestClient, email: str) -> None:
    seed = client.get("/api/v1/auth/csrf")
    response = client.post(
        "/api/v1/auth/login",
        headers={"X-CSRF-Token": seed.json()["data"]["csrf_token"]},
        json={
            "email": email,
            "password": PASSWORD,
            "selected_role": "employee",
        },
    )
    assert response.status_code == 200


def _csrf(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["docuflow_csrf"]}


def _pdf_bytes() -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Fictional purchase order for manager workflow test")
    content = document.tobytes()
    document.close()
    return content


def _extraction() -> ExtractionResult:
    purchase_order = PurchaseOrder(
        purchase_order_number=f"VRL-TEST-{uuid.uuid4().hex[:8]}",
        purchase_order_date=(date.today() - timedelta(days=1)).isoformat(),
        buyer_customer_name="Fictional VRL Buyer",
        supplier_name="Fictional Test Supplier",
        currency="USD",
        delivery_date=None,
        delivery_address=None,
        payment_terms=None,
        line_items=[
            PurchaseOrderLineItem(
                item_number="1",
                product_name="Fictional export carton",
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
        data = response.json()["data"]
        if data["status"] in {expected, "failed"}:
            return data
        time.sleep(0.01)
    raise AssertionError(f"Document did not reach {expected!r} in time.")


def _signature_data_url() -> str:
    image = Image.new("RGBA", (160, 48), (255, 255, 255, 0))
    ImageDraw.Draw(image).line((5, 38, 42, 12, 72, 36, 110, 8, 155, 30), fill=(20, 30, 50, 255), width=3)
    output = BytesIO()
    image.save(output, format="PNG")
    return f"data:image/png;base64,{base64.b64encode(output.getvalue()).decode('ascii')}"


def test_officer_review_manager_queue_approval_and_organization_isolation(
    monkeypatch,
) -> None:
    organization = create_organization(
        "VRL Workflow Test",
        "admin@vrl-workflow.test",
        organization_code="VRLTEST",
        email_domains=["vrl-workflow.test"],
    )
    rival_organization = create_organization(
        "Rival Workflow Test",
        "admin@rival-workflow.test",
        organization_code="RIVALTEST",
        email_domains=["rival-workflow.test"],
    )
    manager = create_user(
        full_name="Fictional VRL Manager",
        email="manager@vrl-workflow.test",
        password=PASSWORD,
        role="manager",
        organization_id=organization["organization_id"],
    )
    officer = create_user(
        full_name="Fictional VRL Officer",
        email="officer@vrl-workflow.test",
        password=PASSWORD,
        role="officer",
        organization_id=organization["organization_id"],
    )
    other_officer = create_user(
        full_name="Second VRL Officer",
        email="other@vrl-workflow.test",
        password=PASSWORD,
        role="officer",
        organization_id=organization["organization_id"],
    )
    organization_admin = create_user(
        full_name="Fictional VRL Organization Admin",
        email="admin-user@vrl-workflow.test",
        password=PASSWORD,
        role="organization_admin",
        organization_id=organization["organization_id"],
    )
    rival_manager = create_user(
        full_name="Fictional Rival Manager",
        email="manager@rival-workflow.test",
        password=PASSWORD,
        role="manager",
        organization_id=rival_organization["organization_id"],
    )
    extraction = _extraction()

    def fake_extract(*args, **kwargs):
        del args, kwargs
        return extraction

    def fail_analysis_ai(*args, **kwargs):
        from modules.ai_engine import OllamaError

        del args
        assert kwargs["allow_external_fallback"] is False
        raise OllamaError(
            "Fictional unavailable Ollama for approval analysis test.",
            fallback_reason="ollama_unavailable",
        )

    monkeypatch.setattr(
        "backend.services.processing.extract_purchase_order",
        fake_extract,
    )
    monkeypatch.setattr(
        "backend.services.approval_assistant.extract_purchase_order",
        fail_analysis_ai,
    )

    with (
        TestClient(app) as officer_client,
        TestClient(app) as manager_client,
        TestClient(app) as second_officer_client,
        TestClient(app) as org_admin_client,
        TestClient(app) as rival_client,
    ):
        _sign_in(officer_client, officer["email"])
        _sign_in(manager_client, manager["email"])
        _sign_in(second_officer_client, other_officer["email"])
        _sign_in(org_admin_client, organization_admin["email"])
        _sign_in(rival_client, rival_manager["email"])

        upload = officer_client.post(
            "/api/v1/documents/upload",
            headers=_csrf(officer_client),
            files={
                "file": (
                    "fictional-vrl-order.pdf",
                    _pdf_bytes(),
                    "application/pdf",
                )
            },
            data={
                "user_comment": (
                    "Fictional test comment: delivery date awaits supplier confirmation."
                )
            },
        )
        assert upload.status_code == 201
        document_id = upload.json()["data"]["document_id"]
        assert _wait_for_status(
            officer_client, document_id, "ready_for_review"
        )["status"] == "ready_for_review"

        details = officer_client.get(f"/api/v1/documents/{document_id}").json()["data"]
        revision = details["current_revision"]
        reviewed = officer_client.patch(
            f"/api/v1/documents/{document_id}/review",
            headers=_csrf(officer_client),
            json={
                "expected_revision_id": revision["revision_id"],
                "reviewed_data": revision["reviewed_data"],
            },
        )
        assert reviewed.status_code == 200
        assert reviewed.json()["data"]["status"] == "Awaiting Approval"

        denied_analysis = officer_client.post(
            f"/api/v1/documents/{document_id}/approval-analysis",
            headers=_csrf(officer_client),
            json={"expected_revision_id": reviewed.json()["data"]["current_revision_id"]},
        )
        assert denied_analysis.status_code == 403
        analysis_response = manager_client.post(
            f"/api/v1/documents/{document_id}/approval-analysis",
            headers=_csrf(manager_client),
            json={"expected_revision_id": reviewed.json()["data"]["current_revision_id"]},
        )
        assert analysis_response.status_code == 200, analysis_response.text
        analysis = analysis_response.json()["data"]
        assert analysis["recommendation"] == "unable_to_verify"
        assert analysis["employee_comment"] == (
            "Fictional test comment: delivery date awaits supplier confirmation."
        )
        assert analysis["revision_id"] == reviewed.json()["data"]["current_revision_id"]
        assert manager_client.get(
            f"/api/v1/documents/{document_id}"
        ).json()["data"]["status"] == "Awaiting Approval"
        cached_analysis = manager_client.post(
            f"/api/v1/documents/{document_id}/approval-analysis",
            headers=_csrf(manager_client),
            json={"expected_revision_id": reviewed.json()["data"]["current_revision_id"]},
        )
        assert cached_analysis.status_code == 200
        assert cached_analysis.json()["data"]["cache_hit"] is True
        stale_analysis = manager_client.post(
            f"/api/v1/documents/{document_id}/approval-analysis",
            headers=_csrf(manager_client),
            json={"expected_revision_id": "stale-fictional-revision"},
        )
        assert stale_analysis.status_code == 409
        assert rival_client.post(
            f"/api/v1/documents/{document_id}/approval-analysis",
            headers=_csrf(rival_client),
            json={"expected_revision_id": reviewed.json()["data"]["current_revision_id"]},
        ).status_code == 404

        manager_queue = manager_client.get(
            "/api/v1/documents",
            params={"status": "Awaiting Approval"},
        ).json()["data"]
        assert manager_queue["total"] == 1
        assert manager_queue["items"][0]["document_id"] == document_id
        assert manager_client.get(
            "/api/v1/dashboard/pending-tasks"
        ).json()["data"][0]["document_id"] == document_id
        assert manager_client.get(
            "/api/v1/dashboard/summary"
        ).json()["data"]["documents_processed"] == 1

        assert second_officer_client.get(
            f"/api/v1/documents/{document_id}"
        ).status_code == 404
        assert second_officer_client.get(
            "/api/v1/documents"
        ).json()["data"]["total"] == 0
        assert org_admin_client.get(
            f"/api/v1/documents/{document_id}"
        ).status_code == 200
        assert org_admin_client.get(
            "/api/v1/documents"
        ).json()["data"]["total"] == 1
        assert rival_client.get(
            f"/api/v1/documents/{document_id}"
        ).status_code == 404
        assert rival_client.get(
            f"/api/v1/documents/{document_id}/export"
        ).status_code == 404

        assert manager_client.get(
            f"/api/v1/documents/{document_id}/export"
        ).status_code == 409
        signature = manager_client.put(
            "/api/v1/auth/signature",
            headers=_csrf(manager_client),
            json={"image_data": _signature_data_url()},
        )
        assert signature.status_code == 200
        approved = manager_client.post(
            f"/api/v1/documents/{document_id}/approve",
            headers=_csrf(manager_client),
            json={
                "employee_confirmed": True,
                "warnings_acknowledged": True,
                "expected_revision_id": reviewed.json()["data"]["current_revision_id"],
                "authorization_method": "employee_signature",
                "signature_consent": True,
                "password": PASSWORD,
            },
        )
        assert approved.status_code == 200, approved.text
        assert approved.json()["data"]["status"] == "Approved"
        recorded_events = get_document_events(
            organization_id=organization["organization_id"],
            document_id=document_id,
        )
        analysis_event = next(
            event for event in recorded_events
            if event["event_type"] == "ai_approval_analysis"
        )
        decision_event = next(
            event for event in recorded_events
            if event["event_type"] == "ai_approval_decision"
        )
        assert analysis_event["details"]["recommendation"] == "unable_to_verify"
        assert decision_event["details"]["final_decision"] == "approved"
        assert decision_event["details"]["manager_agreed_with_recommendation"] is None
        workbook = manager_client.get(
            f"/api/v1/documents/{document_id}/export"
        )
        assert workbook.status_code == 200
        assert workbook.content.startswith(b"PK")
        assert manager_client.get(
            "/api/v1/dashboard/pending-tasks"
        ).json()["data"] == []
        assert manager_client.get(
            "/api/v1/dashboard/summary"
        ).json()["data"]["approved_documents"] == 1

        source = get_document(document_id)
        reviewed_data = source["current_revision"]["reviewed_data"]
        rejected_id = str(uuid.uuid4())
        rejected = create_document_record(
            document_id=rejected_id,
            revision_id=str(uuid.uuid4()),
            document_name="fictional-vrl-order-for-rejection.pdf",
            document_hash=sha256(b"fictional rejected order").hexdigest(),
            original_ai_extraction=reviewed_data,
            reviewed_data=reviewed_data,
            validation_summary={
                "status": "checks_passed",
                "error_count": 0,
                "warning_count": 0,
            },
            organization_id=organization["organization_id"],
            uploaded_by_user_id=officer["user_id"],
            processed_by_user_id=officer["user_id"],
            database_path=get_database_path(),
        )
        save_document_review(
            document_id=rejected_id,
            expected_revision_id=rejected["current_revision_id"],
            original_ai_extraction=reviewed_data,
            reviewed_data=reviewed_data,
            validation_summary={
                "status": "checks_passed",
                "error_count": 0,
                "warning_count": 0,
            },
            organization_id=organization["organization_id"],
            reviewer_user_id=officer["user_id"],
            database_path=get_database_path(),
        )
        rejected_revision = get_document(rejected_id)["current_revision_id"]
        rejection = manager_client.post(
            f"/api/v1/documents/{rejected_id}/reject",
            headers=_csrf(manager_client),
            json={
                "employee_name": manager["full_name"],
                "reason": "Fictional test rejection.",
                "expected_revision_id": rejected_revision,
            },
        )
        assert rejection.status_code == 200
        assert rejection.json()["data"]["status"] == "Rejected"
        assert manager_client.get(
            f"/api/v1/documents/{rejected_id}/export"
        ).status_code == 409
