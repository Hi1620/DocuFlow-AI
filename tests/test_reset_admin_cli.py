from __future__ import annotations

from datetime import datetime, timezone
import sqlite3

import pytest

from backend.cli import create_admin
from backend.cli import reset_admin
from backend.security import audit, create_organization, create_user, verify_password
from modules.benchmark import start_manual_run
from modules.database import get_database_path, initialize_database


OLD_PASSWORD = "Fictional-OldPass1"
NEW_PASSWORD = "Fictional-NewPass2"


def _seed_reset_records(
    admin_role: str = "super_admin",
) -> tuple[str, str, str]:
    initialize_database()
    organization = create_organization(
        "Reset Utility Test",
        "admin@reset-utility.test",
        organization_code="RESET",
        email_domains=["reset-utility.test"],
    )
    admin = create_user(
        full_name="Original Platform Owner",
        email="owner@platform.test",
        password=OLD_PASSWORD,
        role=admin_role,
        organization_id=None,
    )
    audit(
        {"user_id": admin["user_id"], "organization_id": None},
        "historical_admin_action",
        "user",
        admin["user_id"],
    )
    employee = create_user(
        full_name="Fictional Approver",
        email="approver@reset-utility.test",
        password="Fictional-Employee1",
        role="officer",
        organization_id=organization["organization_id"],
    )
    path = get_database_path()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with sqlite3.connect(path) as connection:
        connection.execute(
            """
            INSERT INTO sessions
                (session_id, token_hash, csrf_hash, user_id, expires_at, created_at)
            VALUES ('admin-session', 'token-hash', 'csrf-hash', ?, ?, ?)
            """,
            (admin["user_id"], now, now),
        )
        connection.execute(
            """
            INSERT INTO documents
                (document_name, purchase_order_number, customer, processed_at,
                 status, document_id, organization_id)
            VALUES ('preserved-order.pdf', 'PO-RESET-1', 'Fictional Buyer', ?,
                    'Approved', 'reset-document', ?)
            """,
            (now, organization["organization_id"]),
        )
        connection.execute(
            """
            INSERT INTO document_revisions
                (revision_id, document_id, revision_number,
                 original_ai_extraction_json, base_reviewed_data_json,
                 reviewed_data_json, status, created_at, updated_at)
            VALUES ('reset-revision', 'reset-document', 1, '{}', '{}', '{}',
                    'Approved', ?, ?)
            """,
            (now, now),
        )
        connection.execute(
            """
            INSERT INTO document_authorizations
                (authorization_id, document_id, revision_id, organization_id,
                 content_hash, authorized_by_user_id, authorized_by_name,
                 authorized_by_employee_id, authorized_by_role,
                 authorization_method, status, authorized_at)
            VALUES ('reset-authorization', 'reset-document', 'reset-revision',
                    ?, 'content-hash', ?, 'Fictional Approver', ?,
                    'officer', 'employee_signature', 'authorized', ?)
            """,
            (
                organization["organization_id"],
                employee["user_id"],
                employee["employee_id"],
                now,
            ),
        )

    start_manual_run("po_01_standard.pdf", database_path=path)
    return str(admin["user_id"]), str(organization["organization_id"]), str(employee["user_id"])


def _run_cli(monkeypatch, responses: list[str], passwords: list[str]) -> None:
    answers = iter(responses)
    secrets = iter(passwords)

    def fake_input(prompt: str = "") -> str:
        del prompt
        return next(answers)

    def fake_getpass(prompt: str = "") -> str:
        del prompt
        return next(secrets)

    monkeypatch.setattr("builtins.input", fake_input)
    monkeypatch.setattr(reset_admin, "getpass", fake_getpass)


def test_reset_admin_preserves_identity_history_and_records_backup(
    monkeypatch, tmp_path, capsys
) -> None:
    admin_id, organization_id, employee_id = _seed_reset_records()
    path = get_database_path()
    _run_cli(
        monkeypatch,
        ["RESET", "New Platform Owner", "NEWOWNER@platform.test"],
        [NEW_PASSWORD, NEW_PASSWORD],
    )

    assert reset_admin.main() == 0
    output = capsys.readouterr().out
    assert "Original Platform Owner <owner@platform.test>" in output
    assert "All existing sessions" in output
    assert "newowner@platform.test" in output

    with sqlite3.connect(path) as connection:
        connection.row_factory = sqlite3.Row
        account = connection.execute(
            "SELECT * FROM users WHERE user_id = ?", (admin_id,)
        ).fetchone()
        assert account["full_name"] == "New Platform Owner"
        assert account["email"] == "newowner@platform.test"
        assert account["role"] == "admin"
        assert account["access_role"] == "super_admin"
        assert verify_password(account["password_hash"], NEW_PASSWORD)
        assert connection.execute(
            "SELECT revoked_at FROM sessions WHERE session_id = 'admin-session'"
        ).fetchone()["revoked_at"] is not None
        assert connection.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE action = 'reset_platform_admin_credentials' "
            "AND user_id = ? AND resource_id = ?",
            (admin_id, admin_id),
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE action = 'historical_admin_action' "
            "AND user_id = ?",
            (admin_id,),
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM organizations WHERE organization_id = ?",
            (organization_id,),
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM users WHERE user_id = ?", (employee_id,)
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT status FROM document_authorizations "
            "WHERE authorization_id = 'reset-authorization'"
        ).fetchone()["status"] == "authorized"
        assert connection.execute(
            "SELECT COUNT(*) FROM benchmark_runs"
        ).fetchone()[0] == 1

    backups = list(tmp_path.rglob("*.bak"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0]) as backup:
        original = backup.execute(
            "SELECT user_id, full_name, email FROM users WHERE user_id = ?",
            (admin_id,),
        ).fetchone()
        assert original == (admin_id, "Original Platform Owner", "owner@platform.test")
        assert backup.execute(
            "SELECT revoked_at FROM sessions WHERE session_id = 'admin-session'"
        ).fetchone()[0] is None
        assert backup.execute(
            "SELECT COUNT(*) FROM document_authorizations "
            "WHERE authorization_id = 'reset-authorization'"
        ).fetchone()[0] == 1
        assert backup.execute("SELECT COUNT(*) FROM benchmark_runs").fetchone()[0] == 1
        assert backup.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE action = 'historical_admin_action' "
            "AND user_id = ?",
            (admin_id,),
        ).fetchone()[0] == 1


def test_reset_admin_requires_explicit_confirmation_without_backup(
    monkeypatch, capsys
) -> None:
    admin_id, _, _ = _seed_reset_records()
    path = get_database_path()
    _run_cli(monkeypatch, ["no"], [])

    assert reset_admin.main() == 0
    assert "Reset cancelled" in capsys.readouterr().out
    with sqlite3.connect(path) as connection:
        account = connection.execute(
            "SELECT full_name, email, password_hash FROM users WHERE user_id = ?",
            (admin_id,),
        ).fetchone()
        assert account[:2] == ("Original Platform Owner", "owner@platform.test")
        assert verify_password(account[2], OLD_PASSWORD)
        assert connection.execute(
            "SELECT revoked_at FROM sessions WHERE session_id = 'admin-session'"
        ).fetchone()[0] is None
        assert connection.execute(
            "SELECT COUNT(*) FROM audit_logs WHERE action = 'reset_platform_admin_credentials'"
        ).fetchone()[0] == 0


def test_reset_admin_rejects_mismatched_password_before_backup(
    monkeypatch, tmp_path, capsys
) -> None:
    admin_id, _, _ = _seed_reset_records()
    path = get_database_path()
    _run_cli(
        monkeypatch,
        ["RESET", "New Platform Owner", "newowner@platform.test"],
        [NEW_PASSWORD, "Different-Password3"],
    )

    assert reset_admin.main() == 1
    assert "passwords did not match" in capsys.readouterr().out
    with sqlite3.connect(path) as connection:
        account = connection.execute(
            "SELECT full_name, email, password_hash FROM users WHERE user_id = ?",
            (admin_id,),
        ).fetchone()
        assert account[:2] == ("Original Platform Owner", "owner@platform.test")
        assert verify_password(account[2], OLD_PASSWORD)
    assert list(tmp_path.rglob("*.bak")) == []


def test_reset_admin_rejects_zero_selection_when_multiple_super_admins_exist(
    monkeypatch, capsys
) -> None:
    admin_id, _, _ = _seed_reset_records()
    create_user(
        full_name="Second Platform Owner",
        email="second-owner@platform.test",
        password="Fictional-SecondPass1",
        role="super_admin",
        organization_id=None,
    )
    path = get_database_path()
    _run_cli(monkeypatch, ["0"], [])

    assert reset_admin.main() == 1
    assert "Invalid selection" in capsys.readouterr().out
    with sqlite3.connect(path) as connection:
        account = connection.execute(
            "SELECT full_name, email FROM users WHERE user_id = ?", (admin_id,)
        ).fetchone()
        assert account == ("Original Platform Owner", "owner@platform.test")


def test_reset_admin_recognizes_legacy_platform_admin_role(
    monkeypatch, capsys
) -> None:
    admin_id, _, _ = _seed_reset_records(admin_role="admin")
    path = get_database_path()
    _run_cli(
        monkeypatch,
        ["RESET", "Legacy Owner Updated", "legacy-owner@platform.test"],
        [NEW_PASSWORD, NEW_PASSWORD],
    )

    assert reset_admin.main() == 0
    output = capsys.readouterr().out
    assert "Current platform administrator: Original Platform Owner" in output
    with sqlite3.connect(path) as connection:
        account = connection.execute(
            "SELECT user_id, full_name, email, role, access_role "
            "FROM users WHERE user_id = ?",
            (admin_id,),
        ).fetchone()
        assert account == (
            admin_id,
            "Legacy Owner Updated",
            "legacy-owner@platform.test",
            "admin",
            None,
        )
        assert connection.execute(
            "SELECT COUNT(*) FROM audit_logs "
            "WHERE action = 'reset_platform_admin_credentials' AND user_id = ?",
            (admin_id,),
        ).fetchone()[0] == 1


def test_reset_admin_excludes_organization_admin_accounts(
    capsys,
) -> None:
    initialize_database()
    organization = create_organization(
        "Organization Admin Exclusion",
        "admin@org-exclusion.test",
        organization_code="ORGEX",
        email_domains=["org-exclusion.test"],
    )
    create_user(
        full_name="Organization Administrator",
        email="manager@org-exclusion.test",
        password="Fictional-Organization1",
        role="organization_admin",
        organization_id=organization["organization_id"],
    )

    assert reset_admin.main() == 1
    assert "No platform administrator account was found" in capsys.readouterr().out


@pytest.mark.parametrize("admin_role", ["admin", "super_admin"])
def test_create_admin_uses_shared_detection_for_legacy_and_current_roles(
    admin_role: str, capsys
) -> None:
    _seed_reset_records(admin_role=admin_role)

    assert create_admin.main() == 1
    assert "An administrator already exists" in capsys.readouterr().out
