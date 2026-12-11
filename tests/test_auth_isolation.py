from __future__ import annotations

import hashlib
import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.security import create_organization, create_user
from modules.benchmark import load_expected_extractions
from modules.database import create_document_record, get_database_path, initialize_database


PASSWORD = "FictionalSecure123"


@pytest.fixture
def accounts():
    initialize_database()
    organization_a = create_organization(
        "Northwind Test Exporters",
        "a@northwind.test",
        organization_code="NORTHWIND",
        email_domains=["northwind.test"],
    )
    organization_b = create_organization(
        "Contoso Test Trading",
        "b@contoso.test",
        organization_code="CONTOSO",
        email_domains=["contoso.test"],
    )
    admin = create_user(
        full_name="Test Administrator",
        email="admin@example.test",
        password=PASSWORD,
        role="admin",
        organization_id=None,
    )
    client_a = create_user(
        full_name="Client A",
        email="client-a@northwind.test",
        password=PASSWORD,
        role="client",
        organization_id=organization_a["organization_id"],
    )
    client_b = create_user(
        full_name="Client B",
        email="client-b@contoso.test",
        password=PASSWORD,
        role="client",
        organization_id=organization_b["organization_id"],
    )
    return admin, client_a, client_b, organization_a, organization_b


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


def test_login_role_selection_csrf_logout_disabled_and_expiry(accounts):
    _, client_a_record, _, _, _ = accounts
    with TestClient(app) as client_a:
        assert client_a.get("/api/v1/dashboard/summary").status_code == 401
        assert sign_in(client_a, "client-a@northwind.test", password="WrongPassword123").status_code == 401
        assert sign_in(client_a, "client-a@northwind.test", role="admin").status_code == 401
        assert sign_in(client_a, "client-a@northwind.test").status_code == 200
        assert client_a.get("/api/v1/auth/me").json()["data"]["user"]["role"] == "client"
        assert client_a.get("/api/v1/admin/users").status_code == 403
        assert client_a.post(
            "/api/v1/auth/change-password",
            json={"current_password": PASSWORD, "new_password": "AnotherSecure123"},
        ).status_code == 403

        with TestClient(app) as admin:
            assert sign_in(admin, "admin@example.test", role="admin").status_code == 200
            disabled = admin.patch(
                f"/api/v1/admin/users/{client_a_record['user_id']}/status",
                headers=csrf_headers(admin),
                json={"status": "disabled"},
            )
            assert disabled.status_code == 200
            assert client_a.get("/api/v1/auth/me").status_code == 401
            assert sign_in(client_a, "client-a@northwind.test").status_code == 401

            self_disable = admin.patch(
                f"/api/v1/admin/users/{accounts[0]['user_id']}/status",
                headers=csrf_headers(admin),
                json={"status": "disabled"},
            )
            assert self_disable.status_code == 409


def test_sessions_revoke_logout_and_expiry(accounts):
    _, _, _, _, _ = accounts
    with TestClient(app) as client:
        assert sign_in(client, "client-b@contoso.test").status_code == 200
        session_token = client.cookies.get("docuflow_session")
        assert session_token
        token_hash = hashlib.sha256(session_token.encode()).hexdigest()
        with sqlite3.connect(get_database_path()) as connection:
            connection.execute(
                "UPDATE sessions SET expires_at = ? WHERE token_hash = ?",
                ("2000-01-01T00:00:00+00:00", token_hash),
            )
        assert client.get("/api/v1/auth/me").status_code == 401

        assert sign_in(client, "client-b@contoso.test").status_code == 200
        logged_out = client.post(
            "/api/v1/auth/logout",
            headers=csrf_headers(client),
            json={},
        )
        assert logged_out.status_code == 200
        assert client.get("/api/v1/auth/me").status_code == 401


def test_client_data_isolation_admin_visibility_and_benchmark_scope(accounts):
    _, client_a_record, client_b_record, organization_a, organization_b = accounts
    document_a = add_document(organization_a["organization_id"], "A-PO-001")
    add_document(organization_a["organization_id"], "A-PO-002")
    document_b = add_document(organization_b["organization_id"], "B-PO-001")
    sample = sorted(load_expected_extractions())[0]

    with TestClient(app) as client_a, TestClient(app) as client_b, TestClient(app) as admin:
        assert sign_in(client_a, "client-a@northwind.test").status_code == 200
        assert sign_in(client_b, "client-b@contoso.test").status_code == 200
        assert sign_in(admin, "admin@example.test", role="admin").status_code == 200

        page_a = client_a.get("/api/v1/documents").json()["data"]
        page_b = client_b.get("/api/v1/documents").json()["data"]
        assert page_a["total"] == 2
        assert page_b["total"] == 1
        assert client_a.get(f"/api/v1/documents/{document_b}").status_code == 404
        assert client_a.get(f"/api/v1/documents/{document_b}/preview").status_code == 404
        assert client_a.get(f"/api/v1/documents/{document_b}/export").status_code == 404
        assert client_a.get(f"/api/v1/documents/{document_b}/corrections").status_code == 404
        assert client_a.get(f"/api/v1/documents/{document_b}/status").status_code == 404
        assert client_a.post(
            f"/api/v1/documents/{document_b}/process",
            headers=csrf_headers(client_a),
        ).status_code == 404
        assert client_a.get("/api/v1/dashboard/summary").json()["data"]["documents_processed"] == 2
        assert client_b.get("/api/v1/dashboard/summary").json()["data"]["documents_processed"] == 1

        run_a = client_a.post(
            "/api/v1/benchmarks/manual",
            headers=csrf_headers(client_a),
            json={"action": "start", "sample_document_reference": sample},
        ).json()["data"]
        run_b = client_b.post(
            "/api/v1/benchmarks/manual",
            headers=csrf_headers(client_b),
            json={"action": "start", "sample_document_reference": sample},
        ).json()["data"]
        assert [run["run_id"] for run in client_a.get("/api/v1/benchmarks/runs").json()["data"]] == [run_a["run_id"]]
        assert [run["run_id"] for run in client_b.get("/api/v1/benchmarks/runs").json()["data"]] == [run_b["run_id"]]

        assert admin.get("/api/v1/documents").json()["data"]["total"] == 3
        assert admin.get(f"/api/v1/documents/{document_a}").status_code == 200
        assert admin.get("/api/v1/benchmarks/runs").json()["data"]
        assert admin.get("/api/v1/admin/users").status_code == 200

        logs = admin.get("/api/v1/admin/audit-logs").json()["data"]
        assert any(
            item["action"] == "access_document" and item["resource_id"] == document_a
            for item in logs
        )
