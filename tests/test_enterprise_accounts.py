from __future__ import annotations

import base64
import hashlib
from io import BytesIO
import uuid

from fastapi.testclient import TestClient
from PIL import Image

from backend.main import app
from backend.security import create_organization, create_user, list_organizations
from modules.database import create_document_record, get_document, initialize_database


PASSWORD = "FictionalSecure123"


def sign_in(
    client: TestClient,
    email: str,
    selected_role: str = "employee",
    password: str = PASSWORD,
):
    seed = client.get("/api/v1/auth/csrf")
    return client.post(
        "/api/v1/auth/login",
        headers={"X-CSRF-Token": seed.json()["data"]["csrf_token"]},
        json={
            "email": email,
            "password": password,
            "selected_role": selected_role,
        },
    )


def csrf_headers(client: TestClient) -> dict[str, str]:
    return {"X-CSRF-Token": client.cookies["docuflow_csrf"]}


def image_data_url(color: tuple[int, int, int]) -> str:
    image = Image.new("RGB", (48, 32), color)
    output = BytesIO()
    image.save(output, format="PNG")
    return f"data:image/png;base64,{base64.b64encode(output.getvalue()).decode('ascii')}"


def make_document(organization_id: str, owner_id: str, name: str) -> str:
    document_id = str(uuid.uuid4())
    reviewed = {
        "purchase_order_number": name,
        "buyer_customer_name": name,
        "supplier_name": "Fictional Supplier",
        "currency": "USD",
        "line_items": [],
        "grand_total": "100.00",
    }
    create_document_record(
        document_id=document_id,
        revision_id=str(uuid.uuid4()),
        document_name=f"{name}.pdf",
        document_hash=hashlib.sha256(name.encode()).hexdigest(),
        original_ai_extraction=reviewed,
        reviewed_data=reviewed,
        organization_id=organization_id,
        uploaded_by_user_id=owner_id,
        processed_by_user_id=owner_id,
    )
    return document_id


def enterprise_accounts():
    fedx = create_organization(
        "FedX Test Logistics",
        "admin@fedx.test",
        organization_code="FEDX",
        email_domains=["FEDX.TEST."],
    )
    other = create_organization(
        "Rival Test Logistics",
        "admin@rival.test",
        organization_code="RIVAL",
        email_domains=["rival.test"],
    )
    super_admin = create_user(
        full_name="Platform Admin",
        email="root@platform.test",
        password=PASSWORD,
        role="admin",
        organization_id=None,
    )
    org_admin = create_user(
        full_name="Organization Admin",
        email="orgadmin@fedx.test",
        password=PASSWORD,
        role="organization_admin",
        organization_id=fedx["organization_id"],
    )
    manager = create_user(
        full_name="Priya Manager",
        email="priya_manager_1@fedx.test",
        password=PASSWORD,
        role="manager",
        organization_id=fedx["organization_id"],
        department="Operations",
        designation="Manager",
    )
    officer = create_user(
        full_name="Riya Officer",
        email="riya_officer_1@fedx.test",
        password=PASSWORD,
        role="officer",
        organization_id=fedx["organization_id"],
        department="Operations",
        designation="Officer",
        manager_user_id=manager["user_id"],
    )
    other_officer = create_user(
        full_name="Rahul Officer",
        email="rahul_officer_2@fedx.test",
        password=PASSWORD,
        role="officer",
        organization_id=fedx["organization_id"],
        manager_user_id=None,
    )
    rival_officer = create_user(
        full_name="Rival Officer",
        email="employee@rival.test",
        password=PASSWORD,
        role="officer",
        organization_id=other["organization_id"],
    )
    return fedx, other, super_admin, org_admin, manager, officer, other_officer, rival_officer


def test_organization_creation_commits_persists_and_is_super_admin_only():
    existing = create_organization(
        "Existing Fictional Tenant",
        "admin@existing.test",
        organization_code="EXIST",
        email_domains=["existing.test"],
    )
    super_admin = create_user(
        full_name="Platform Admin",
        email="root@platform.test",
        password=PASSWORD,
        role="admin",
        organization_id=None,
    )
    organization_admin = create_user(
        full_name="Existing Organization Admin",
        email="orgadmin@existing.test",
        password=PASSWORD,
        role="organization_admin",
        organization_id=existing["organization_id"],
    )
    request_body = {
        "company_name": "FedX Test Logistics",
        "contact_email": "admin@fedx.test",
        "organization_code": "FEDX",
        "allowed_email_domains": ["FEDX.TEST."],
    }

    with TestClient(app) as admin, TestClient(app) as org_admin:
        assert sign_in(admin, "root@platform.test", "admin").status_code == 200
        response = admin.post(
            "/api/v1/admin/organizations",
            headers=csrf_headers(admin),
            json=request_body,
        )
        assert response.status_code == 201
        created = response.json()["data"]
        assert created["organization_id"]
        assert created["email_domains"] == ["fedx.test"]

        listed = admin.get("/api/v1/admin/organizations")
        assert listed.status_code == 200
        assert any(
            item["organization_id"] == created["organization_id"]
            for item in listed.json()["data"]
        )

        initialize_database()
        persisted = next(
            item
            for item in list_organizations()
            if item["organization_id"] == created["organization_id"]
        )
        assert persisted["company_name"] == request_body["company_name"]

        duplicate_code = admin.post(
            "/api/v1/admin/organizations",
            headers=csrf_headers(admin),
            json={**request_body, "allowed_email_domains": ["another.test"]},
        )
        assert duplicate_code.status_code == 409
        duplicate_domain = admin.post(
            "/api/v1/admin/organizations",
            headers=csrf_headers(admin),
            json={**request_body, "organization_code": "OTHER"},
        )
        assert duplicate_domain.status_code == 409
        invalid_domain = admin.post(
            "/api/v1/admin/organizations",
            headers=csrf_headers(admin),
            json={**request_body, "organization_code": "PERSONAL", "allowed_email_domains": ["gmail.com"]},
        )
        assert invalid_domain.status_code == 422

        assert sign_in(org_admin, "orgadmin@existing.test").status_code == 200
        forbidden = org_admin.post(
            "/api/v1/admin/organizations",
            headers=csrf_headers(org_admin),
            json={**request_body, "organization_code": "FORBIDDEN", "allowed_email_domains": ["forbidden.test"]},
        )
        assert forbidden.status_code == 403

        organization_ids = {item["organization_id"] for item in list_organizations()}
        assert created["organization_id"] in organization_ids
        assert not any(item["organization_code"] in {"PERSONAL", "FORBIDDEN"} for item in list_organizations())


def test_super_admin_employee_creation_persists_login_and_scopes_access():
    organization = create_organization(
        "FedX Employee Test",
        "admin@fedx.test",
        organization_code="FEDX",
        email_domains=["fedx.test"],
    )
    create_user(
        full_name="Platform Admin",
        email="root@platform.test",
        password=PASSWORD,
        role="admin",
        organization_id=None,
    )
    org_admin = create_user(
        full_name="FedX Admin",
        email="orgadmin@fedx.test",
        password=PASSWORD,
        role="organization_admin",
        organization_id=organization["organization_id"],
    )
    employee_body = {
        "full_name": "Riya Officer",
        "email": "riya_officer_1@fedx.test",
        "password": PASSWORD,
        "role": "officer",
        "organization_id": organization["organization_id"],
    }

    with (
        TestClient(app) as admin,
        TestClient(app) as organization_admin,
        TestClient(app) as employee_client,
        TestClient(app) as disabled_client,
    ):
        assert sign_in(admin, "root@platform.test", "admin").status_code == 200
        created_response = admin.post(
            "/api/v1/admin/users",
            headers=csrf_headers(admin),
            json=employee_body,
        )
        assert created_response.status_code == 201
        employee = created_response.json()["data"]
        assert employee["employee_id"] == "FEDX-OFF-001"
        assert employee["status"] == "active"
        assert employee["must_change_password"] is True

        assert sign_in(employee_client, employee_body["email"]).status_code == 200
        current_user = employee_client.get("/api/v1/auth/me").json()["data"]["user"]
        assert current_user["user_id"] == employee["user_id"]
        assert current_user["role"] == "officer"
        assert current_user["organization_id"] == organization["organization_id"]
        changed_password = "FictionalChanged456"
        password_change = employee_client.post(
            "/api/v1/auth/change-password",
            headers=csrf_headers(employee_client),
            json={
                "current_password": PASSWORD,
                "new_password": changed_password,
            },
        )
        assert password_change.status_code == 200
        assert sign_in(
            employee_client,
            employee_body["email"],
            password=changed_password,
        ).status_code == 200

        own_document = make_document(
            organization["organization_id"],
            employee["user_id"],
            "FEDX-OWN-001",
        )
        other_employee = create_user(
            full_name="Other Officer",
            email="other_officer@fedx.test",
            password=PASSWORD,
            role="officer",
            organization_id=organization["organization_id"],
        )
        private_document = make_document(
            organization["organization_id"],
            other_employee["user_id"],
            "FEDX-PRIVATE-002",
        )
        assert employee_client.get(f"/api/v1/documents/{own_document}").status_code == 200
        assert employee_client.get(f"/api/v1/documents/{private_document}").status_code == 404

        duplicate_email = admin.post(
            "/api/v1/admin/users",
            headers=csrf_headers(admin),
            json={**employee_body, "employee_id": "FEDX-OFF-099"},
        )
        assert duplicate_email.status_code == 409
        duplicate_employee_id = admin.post(
            "/api/v1/admin/users",
            headers=csrf_headers(admin),
            json={
                **employee_body,
                "email": "duplicate_id@fedx.test",
                "employee_id": employee["employee_id"],
            },
        )
        assert duplicate_employee_id.status_code == 409
        invalid_domain = admin.post(
            "/api/v1/admin/users",
            headers=csrf_headers(admin),
            json={**employee_body, "email": "riya@other.test"},
        )
        assert invalid_domain.status_code == 422

        disabled = admin.post(
            "/api/v1/admin/users",
            headers=csrf_headers(admin),
            json={
                **employee_body,
                "full_name": "Disabled Officer",
                "email": "disabled@fedx.test",
                "status": "disabled",
            },
        )
        assert disabled.status_code == 201
        assert disabled.json()["data"]["status"] == "disabled"
        assert sign_in(disabled_client, "disabled@fedx.test").status_code == 401

        assert sign_in(organization_admin, "orgadmin@fedx.test").status_code == 200
        forbidden = organization_admin.post(
            "/api/v1/admin/users",
            headers=csrf_headers(organization_admin),
            json={**employee_body, "email": "blocked@fedx.test"},
        )
        assert forbidden.status_code == 403

        initialize_database()
        organizations = admin.get("/api/v1/admin/organizations").json()["data"]
        saved = next(item for item in organizations if item["organization_id"] == organization["organization_id"])
        assert saved["user_count"] == 4
        assert created_response.json()["data"]["employee_id"] == employee["employee_id"]


def test_domain_matching_requires_existing_account_and_rejects_lookalikes():
    fedx, _, super_admin, _, _, _, _, _ = enterprise_accounts()
    with TestClient(app) as root:
        assert sign_in(root, "root@platform.test", "admin").status_code == 200
        denied = root.post(
            "/api/v1/admin/users",
            headers=csrf_headers(root),
            json={
                "full_name": "Unauthorized Domain",
                "email": "someone@fedx.test.attacker.test",
                "password": PASSWORD,
                "role": "officer",
                "organization_id": fedx["organization_id"],
            },
        )
        assert denied.status_code == 422
        assert denied.json()["error"]["code"] == "invalid_value"
        assert sign_in(root, "new-hire@fedx.test").status_code == 401


def test_roles_scope_employee_documents_and_monitoring():
    (
        fedx,
        rival,
        _,
        org_admin_record,
        manager_record,
        officer_record,
        other_officer_record,
        rival_officer_record,
    ) = enterprise_accounts()
    managed_document = make_document(
        fedx["organization_id"], officer_record["user_id"], "FEDX-MANAGED-001"
    )
    private_document = make_document(
        fedx["organization_id"], other_officer_record["user_id"], "FEDX-PRIVATE-002"
    )
    rival_document = make_document(
        rival["organization_id"], rival_officer_record["user_id"], "RIVAL-PRIVATE-001"
    )

    with (
        TestClient(app) as officer,
        TestClient(app) as manager,
        TestClient(app) as org_admin,
        TestClient(app) as root,
    ):
        assert sign_in(officer, "riya_officer_1@fedx.test").status_code == 200
        assert sign_in(manager, "priya_manager_1@fedx.test").status_code == 200
        assert sign_in(org_admin, "orgadmin@fedx.test").status_code == 200
        assert sign_in(root, "root@platform.test", "admin").status_code == 200

        assert officer.get(f"/api/v1/documents/{managed_document}").status_code == 200
        owned = officer.get(f"/api/v1/documents/{managed_document}").json()["data"]
        assert owned["uploaded_by_user_id"] == officer_record["user_id"]
        assert owned["processed_by_user_id"] == officer_record["user_id"]
        assert officer.get(f"/api/v1/documents/{private_document}").status_code == 404
        assert officer.get("/api/v1/dashboard/summary").json()["data"]["documents_processed"] == 1
        assert officer.get("/api/v1/dashboard/recent-documents").json()["data"][0]["document_id"] == managed_document
        assert officer.get("/api/v1/dashboard/activity-history").json()["data"]
        assert officer.post(
            f"/api/v1/documents/{managed_document}/approve",
            headers=csrf_headers(officer),
            json={
                "employee_confirmed": True,
                "warnings_acknowledged": True,
                "expected_revision_id": "untrusted",
                "authorization_method": "employee_signature",
                "signature_consent": True,
                "password": PASSWORD,
            },
        ).status_code == 403
        assert officer.get(
            "/api/v1/documents",
            params={"organization_id": rival["organization_id"]},
        ).status_code == 403
        assert manager.get(f"/api/v1/documents/{managed_document}").status_code == 200
        assert manager.get(f"/api/v1/documents/{private_document}").status_code == 200
        assert manager.get(f"/api/v1/documents/{rival_document}").status_code == 404
        manager_documents = manager.get("/api/v1/documents").json()["data"]
        assert manager_documents["total"] == 2
        assert {
            item["document_id"] for item in manager_documents["items"]
        } == {managed_document, private_document}
        assert (
            manager.get("/api/v1/dashboard/summary").json()["data"][
                "documents_processed"
            ]
            == 2
        )
        assert manager.get(
            "/api/v1/documents",
            params={"organization_id": rival["organization_id"]},
        ).status_code == 403

        assert org_admin.get(f"/api/v1/documents/{private_document}").status_code == 200
        assert org_admin.get(f"/api/v1/documents/{rival_document}").status_code == 404
        assert org_admin.get("/api/v1/admin/overview").status_code == 403
        assert org_admin.get("/api/v1/dashboard/organization").status_code == 200
        assert root.get(f"/api/v1/documents/{rival_document}").status_code == 200

        created = org_admin.post(
            "/api/v1/admin/employees",
            headers=csrf_headers(org_admin),
            json={
                "full_name": "admin01 lookalike",
                "email": "admin01@fedx.test",
                "password": "NewFictionalSecure123",
                "role": "officer",
                "department": "Operations",
                "designation": "Officer",
            },
        )
        assert created.status_code == 201
        account = created.json()["data"]
        assert account["role"] == "officer"
        assert account["employee_id"].startswith("FEDX-OFF-")
        updated_employee = org_admin.patch(
            f"/api/v1/admin/employees/{account['user_id']}",
            headers=csrf_headers(org_admin),
            json={
                "full_name": "Updated employee name",
                "email": "admin01@fedx.test",
                "role": "officer",
                "designation": "Senior Officer",
            },
        )
        assert updated_employee.status_code == 200
        assert updated_employee.json()["data"]["employee_id"] == account["employee_id"]
        assert org_admin.patch(
            f"/api/v1/admin/employees/{rival_officer_record['user_id']}",
            headers=csrf_headers(org_admin),
            json={
                "full_name": "Cross tenant",
                "email": "employee@rival.test",
                "role": "officer",
            },
        ).status_code == 404
        assert manager.patch(
            f"/api/v1/admin/employees/{officer_record['user_id']}/status",
            headers=csrf_headers(manager),
            json={"status": "disabled"},
        ).status_code == 403


def test_domains_only_superadmin_configures_and_deactivation_revokes_sessions():
    fedx, _, _, org_admin_record, _, officer_record, _, _ = enterprise_accounts()
    with TestClient(app) as root, TestClient(app) as org_admin, TestClient(app) as officer:
        assert sign_in(root, "root@platform.test", "admin").status_code == 200
        assert sign_in(org_admin, "orgadmin@fedx.test").status_code == 200
        assert sign_in(officer, "riya_officer_1@fedx.test").status_code == 200
        path = f"/api/v1/admin/organizations/{fedx['organization_id']}/domains"
        assert org_admin.put(
            path,
            headers=csrf_headers(org_admin),
            json={"allowed_email_domains": ["new-fedx.test"]},
        ).status_code == 403
        updated = root.put(
            path,
            headers=csrf_headers(root),
            json={"allowed_email_domains": ["FEDX.TEST."]},
        )
        assert updated.status_code == 200
        assert sign_in(org_admin, "orgadmin@fedx.test").status_code == 200

        status = org_admin.patch(
            f"/api/v1/admin/employees/{officer_record['user_id']}/status",
            headers=csrf_headers(org_admin),
            json={"status": "disabled"},
        )
        assert status.status_code == 200
        assert officer.get("/api/v1/auth/me").status_code == 401
        assert sign_in(officer, "riya_officer_1@fedx.test").status_code == 401
        assert org_admin_record["organization_id"] == fedx["organization_id"]
