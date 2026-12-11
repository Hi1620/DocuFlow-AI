from __future__ import annotations

import hashlib
import uuid

from fastapi.testclient import TestClient

from backend.main import app
from backend.security import create_organization, create_user
from modules.database import create_document_record


PASSWORD = "FictionalSecure123"


def sign_in(client: TestClient, email: str, role: str = "client", password: str = PASSWORD):
    seed = client.get("/api/v1/auth/csrf")
    assert seed.status_code == 200
    return client.post(
        "/api/v1/auth/login",
        headers={"X-CSRF-Token": seed.json()["data"]["csrf_token"]},
        json={"email": email, "password": password, "selected_role": role},
    )


def csrf_headers(client: TestClient) -> dict[str, str]:
    token = client.cookies.get("docuflow_csrf")
    assert token
    return {"X-CSRF-Token": token}


def add_document(organization_id: str, name: str) -> str:
    document_id = str(uuid.uuid4())
    reviewed = {
        "purchase_order_number": name,
        "buyer_customer_name": name,
        "supplier_name": "Fictional Supplier",
        "currency": "USD",
        "line_items": [],
        "grand_total": "125.00",
    }
    create_document_record(
        document_id=document_id,
        revision_id=str(uuid.uuid4()),
        document_name=f"{name}.pdf",
        document_hash=hashlib.sha256(name.encode()).hexdigest(),
        original_ai_extraction=reviewed,
        reviewed_data=reviewed,
        organization_id=organization_id,
    )
    return document_id


def accounts():
    organization_a = create_organization(
        "Northwind Admin Test",
        "admin@northwind.test",
        organization_code="NORTHWIND",
        email_domains=["northwind.test"],
    )
    organization_b = create_organization(
        "Contoso Admin Test",
        "admin@contoso.test",
        organization_code="CONTOSO",
        email_domains=["contoso.test"],
    )
    admin = create_user(
        full_name="Test Admin",
        email="admin-phase2@example.test",
        password=PASSWORD,
        role="admin",
        organization_id=None,
    )
    client_a = create_user(
        full_name="Client A",
        email="client-a-phase2@northwind.test",
        password=PASSWORD,
        role="client",
        organization_id=organization_a["organization_id"],
    )
    client_b = create_user(
        full_name="Client B",
        email="client-b-phase2@contoso.test",
        password=PASSWORD,
        role="client",
        organization_id=organization_b["organization_id"],
    )
    return admin, client_a, client_b, organization_a, organization_b


def test_admin_crud_temporary_password_and_enforced_change():
    _, client_record, _, organization, _ = accounts()
    with TestClient(app) as admin, TestClient(app) as client:
        assert sign_in(admin, "admin-phase2@example.test", "admin").status_code == 200
        assert admin.patch(
            f"/api/v1/admin/organizations/{organization['organization_id']}",
            headers=csrf_headers(admin),
            json={"company_name": "Northwind Updated", "contact_email": "updated@example.test"},
        ).status_code == 200
        updated = admin.patch(
            f"/api/v1/admin/users/{client_record['user_id']}",
            headers=csrf_headers(admin),
            json={
                "full_name": "Client A Updated",
                "email": "client-a-updated-phase2@northwind.test",
                "organization_id": organization["organization_id"],
            },
        )
        assert updated.status_code == 200

        created = admin.post(
            "/api/v1/admin/users",
            headers=csrf_headers(admin),
            json={
                "full_name": "Created Client",
                "email": "created-client-phase2@northwind.test",
                "password": "TemporarySecure123",
                "role": "client",
                "organization_id": organization["organization_id"],
            },
        )
        assert created.status_code == 201
        assert created.json()["data"]["must_change_password"] is True
        assert sign_in(
            client,
            "created-client-phase2@northwind.test",
            password="TemporarySecure123",
        ).status_code == 200
        assert client.get("/api/v1/auth/me").json()["data"]["user"]["must_change_password"] is True

        assert sign_in(client, "client-a-updated-phase2@northwind.test").status_code == 200
        assert client.get("/api/v1/auth/me").json()["data"]["user"]["must_change_password"] is False
        reset = admin.post(
            f"/api/v1/admin/users/{client_record['user_id']}/reset-password",
            headers=csrf_headers(admin),
            json={},
        )
        assert reset.status_code == 200
        temporary_password = reset.json()["data"]["temporary_password"]
        assert len(temporary_password) >= 12
        assert client.get("/api/v1/auth/me").status_code == 401
        assert sign_in(client, "client-a-updated-phase2@northwind.test", password=temporary_password).status_code == 200
        assert client.get("/api/v1/auth/me").json()["data"]["user"]["must_change_password"] is True
        blocked = client.get("/api/v1/dashboard/summary")
        assert blocked.status_code == 403
        assert blocked.json()["error"]["code"] == "password_change_required"

        new_password = "FictionalChanged456"
        changed = client.post(
            "/api/v1/auth/change-password",
            headers=csrf_headers(client),
            json={"current_password": temporary_password, "new_password": new_password},
        )
        assert changed.status_code == 200
        assert client.get("/api/v1/auth/me").status_code == 401
        assert sign_in(client, "client-a-updated-phase2@northwind.test", password=new_password).status_code == 200
        assert client.get("/api/v1/auth/me").json()["data"]["user"]["must_change_password"] is False


def test_progress_reports_and_document_filters_are_tenant_safe():
    _, client_a_record, _, organization_a, organization_b = accounts()
    document_a = add_document(organization_a["organization_id"], "A-PHASE2-001")
    add_document(organization_b["organization_id"], "B-PHASE2-001")

    with TestClient(app) as admin, TestClient(app) as client_a:
        assert sign_in(admin, "admin-phase2@example.test", "admin").status_code == 200
        assert sign_in(client_a, "client-a-phase2@northwind.test").status_code == 200
        admin_page = admin.get(
            f"/api/v1/documents?organization_id={organization_a['organization_id']}"
        ).json()["data"]
        assert admin_page["total"] == 1
        assert admin_page["items"][0]["document_id"] == document_a
        assert admin_page["items"][0]["organization_id"] == organization_a["organization_id"]
        denied_filter = client_a.get(
            f"/api/v1/documents?organization_id={organization_b['organization_id']}"
        )
        assert denied_filter.status_code == 403

        progress = admin.get(
            "/api/v1/admin/progress",
            params={
                "organization_id": organization_a["organization_id"],
                "user_id": client_a_record["user_id"],
                "period": "monthly",
            },
        )
        assert progress.status_code == 200
        payload = progress.json()["data"]
        assert payload["documents"]["documents_processed"] == 1
        assert payload["selected_user"]["user_id"] == client_a_record["user_id"]
        assert payload["document_attribution_available"] is False

        report = admin.get("/api/v1/admin/reports")
        assert report.status_code == 200
        assert report.json()["data"]["documents"]["documents_processed"] == 2
        comparison = report.json()["data"]["organization_comparison"]
        assert {item["organization_id"] for item in comparison} >= {
            organization_a["organization_id"],
            organization_b["organization_id"],
        }
        logs = admin.get(
            "/api/v1/admin/audit-logs",
            params={"organization_id": organization_a["organization_id"], "limit": 500},
        )
        assert logs.status_code == 200
        assert all(
            entry["organization_id"] == organization_a["organization_id"]
            for entry in logs.json()["data"]
        )


def test_disabled_organization_revokes_access_and_legacy_is_not_assignable():
    _, client_a_record, _, organization_a, _ = accounts()
    with TestClient(app) as admin, TestClient(app) as client:
        assert sign_in(admin, "admin-phase2@example.test", "admin").status_code == 200
        assert sign_in(client, "client-a-phase2@northwind.test").status_code == 200
        disabled = admin.patch(
            f"/api/v1/admin/organizations/{organization_a['organization_id']}/status",
            headers=csrf_headers(admin),
            json={"status": "disabled"},
        )
        assert disabled.status_code == 200
        assert client.get("/api/v1/auth/me").status_code == 401
        assert sign_in(client, "client-a-phase2@northwind.test").status_code == 401
        assert admin.patch(
            f"/api/v1/admin/users/{client_a_record['user_id']}",
            headers=csrf_headers(admin),
            json={
                "full_name": "Client A",
                "email": "client-a-phase2@northwind.test",
                "organization_id": "legacy-org",
            },
        ).status_code == 422
