from __future__ import annotations

from datetime import date, datetime
import sqlite3
from pathlib import Path

from fastapi import Request
from fastapi.testclient import TestClient

from backend.main import app
from backend.security import get_current_user
from backend.services.productivity import (
    IST,
    build_weekly_productivity_report,
    resolve_productivity_range,
)
from modules.benchmark import compare_sample_extraction, load_expected_extractions
from modules.database import (
    create_document_record,
    get_productivity_records,
    initialize_database,
)


_SAMPLE = "po_01_standard.pdf"
_EXPECTED = load_expected_extractions()[_SAMPLE]
_EXPECTED_FIELD_COUNT = compare_sample_extraction(_SAMPLE, _EXPECTED).expected_field_count


def _confirmed_pair(
    *,
    pair_id: str = "pair-1",
    organization_id: str = "org-a",
    completed_at: str = "2026-02-02T00:15:00+05:30",
    manual_seconds: float = 3600,
    ai_seconds: float = 1800,
) -> tuple[dict, dict, dict]:
    manual_id = f"{pair_id}-manual"
    ai_id = f"{pair_id}-ai"
    common = {
        "pair_id": pair_id,
        "organization_id": organization_id,
        "status": "completed",
        "sample_document_reference": _SAMPLE,
        "time_basis": "elapsed_wall_clock",
        "measurement_source": "user_reported",
        "expected_field_count": _EXPECTED_FIELD_COUNT,
        "output_requirements_version": "purchase_order_v1",
        "created_at": "2026-02-01T10:00:00+00:00",
    }
    manual = {
        **common,
        "run_id": manual_id,
        "processing_method": "manual",
        "manual_entry_duration_seconds": manual_seconds,
    }
    ai = {
        **common,
        "run_id": ai_id,
        "processing_method": "ai_assisted",
        "total_end_to_end_duration_seconds": ai_seconds,
        "completed_at": completed_at,
    }
    pairing = {
        "pair_id": pair_id,
        "manual_run_id": manual_id,
        "ai_run_id": ai_id,
        "organization_id": organization_id,
        "output_requirements_confirmed": True,
    }
    return manual, ai, pairing


def _report(
    *,
    runs: list[dict],
    pairings: list[dict],
    documents: list[dict] | None = None,
    approval_events: list[dict] | None = None,
) -> dict:
    return build_weekly_productivity_report(
        documents=documents or [],
        approval_events=approval_events or [],
        runs=runs,
        pairings=pairings,
        date_from=date(2026, 2, 2),
        date_to=date(2026, 2, 8),
        now=datetime(2026, 2, 4, 12, tzinfo=IST),
    )


def test_productivity_uses_confirmed_pairs_and_excludes_pending_from_estimates() -> None:
    manual, ai, pairing = _confirmed_pair()
    report = _report(
        runs=[manual, ai],
        pairings=[pairing],
        documents=[
            {
                "document_id": "approved",
                "created_at": "2026-02-02T08:00:00+05:30",
                "approval_timestamp": "2026-02-02T09:00:00+05:30",
                "status": "Approved",
                "export_eligible": True,
            },
            {
                "document_id": "pending",
                "created_at": "2026-02-03T08:00:00+05:30",
                "status": "Awaiting Approval",
                "reviewed_by_user_id": "reviewer",
                "export_eligible": False,
            },
            {
                "document_id": "rejected",
                "created_at": "2026-02-03T08:00:00+05:30",
                "status": "Rejected",
                "export_eligible": False,
            },
        ],
    )

    assert report["measured_pair_count"] == 1
    assert report["measured_manual_seconds"] == 3600
    assert report["measured_ai_assisted_seconds"] == 1800
    assert report["measured_hours_saved"] == 0.5
    assert report["estimated_operational_hours_saved"] == 0.5
    assert report["documents_processed"] == 3
    assert report["documents_approved"] == 1
    assert report["pending_approval"] == 1
    assert report["daily_hours_saved"][0]["hours_saved"] == 0.5


def test_productivity_deduplicates_pairings_and_preserves_negative_savings() -> None:
    manual, ai, pairing = _confirmed_pair(
        manual_seconds=100,
        ai_seconds=130,
    )
    report = _report(
        runs=[manual, ai],
        pairings=[pairing, dict(pairing)],
    )

    assert report["measured_pair_count"] == 1
    assert report["measured_hours_saved"] == -30 / 3600
    assert report["time_reduction_percentage"] == -30
    assert report["estimated_operational_hours_saved"] == 0


def test_productivity_reports_insufficient_data_without_confirmed_pairs() -> None:
    report = _report(runs=[], pairings=[])

    assert report["measured_data_available"] is False
    assert report["measured_hours_saved"] is None
    assert report["measured_manual_seconds"] is None
    assert report["estimated_operational_hours_saved"] is None


def test_productivity_ranges_use_monday_to_sunday_in_ist() -> None:
    now = datetime.fromisoformat("2026-02-04T00:15:00+05:30")

    assert resolve_productivity_range("current_week", now=now) == (
        date(2026, 2, 2),
        date(2026, 2, 8),
    )
    assert resolve_productivity_range("previous_week", now=now) == (
        date(2026, 1, 26),
        date(2026, 2, 1),
    )
    assert resolve_productivity_range(
        "custom",
        date_from="2026-02-01",
        date_to="2026-02-02",
        now=now,
    ) == (date(2026, 2, 1), date(2026, 2, 2))
    try:
        resolve_productivity_range("custom", date_from="2026-02-02", now=now)
    except ValueError as exc:
        assert "Both dates are required" in str(exc)
    else:
        raise AssertionError("A custom range missing its end date must be rejected.")


def test_organization_productivity_endpoint_always_uses_authenticated_scope(
    monkeypatch,
) -> None:
    captured: dict = {}

    def fake_report(**kwargs):
        captured.update(kwargs)
        return {"date_from": "2026-02-02", "date_to": "2026-02-08"}

    monkeypatch.setattr(
        "backend.services.productivity.get_weekly_productivity_report",
        fake_report,
    )
    monkeypatch.setattr("backend.routers.auth.audit", lambda *args, **kwargs: None)
    previous_override = app.dependency_overrides.get(get_current_user)

    def authenticated_organization_admin(request: Request) -> dict:
        user = {
            "user_id": "fictional-org-admin",
            "full_name": "Fictional Organization Admin",
            "role": "organization_admin",
            "organization_id": "org-private",
        }
        request.state.user = user
        return user

    app.dependency_overrides[get_current_user] = authenticated_organization_admin
    try:
        with TestClient(app) as client:
            response = client.get(
                "/api/v1/organization/reports/productivity",
                params={
                    "period": "custom",
                    "date_from": "2026-02-02",
                    "date_to": "2026-02-08",
                    "organization_id": "org-other",
                },
            )
    finally:
        if previous_override is None:
            app.dependency_overrides.pop(get_current_user, None)
        else:
            app.dependency_overrides[get_current_user] = previous_override

    assert response.status_code == 200
    assert captured["organization_id"] == "org-private"


def test_productivity_database_query_filters_documents_by_organization(
    tmp_path: Path,
) -> None:
    database_path = tmp_path / "productivity.db"
    initialize_database(database_path)
    with sqlite3.connect(database_path) as connection:
        connection.executemany(
            """
            INSERT OR IGNORE INTO organizations (
                organization_id, company_name, contact_email, created_at, updated_at
            ) VALUES (?, ?, '', '2026-01-01', '2026-01-01')
            """,
            [("org-a", "Fictional A"), ("org-b", "Fictional B")],
        )
    for organization_id, document_id, document_hash in (
        ("org-a", "doc-a", "a" * 64),
        ("org-b", "doc-b", "b" * 64),
    ):
        create_document_record(
            document_id=document_id,
            revision_id=f"revision-{document_id}",
            document_name=f"{document_id}.pdf",
            document_hash=document_hash,
            original_ai_extraction={},
            reviewed_data={},
            organization_id=organization_id,
            database_path=database_path,
        )

    records = get_productivity_records(
        organization_id="org-a",
        database_path=database_path,
    )

    assert [document["document_id"] for document in records["documents"]] == ["doc-a"]
