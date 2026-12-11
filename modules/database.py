"""Local SQLite storage for purchase orders and their review history."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any, Generator, Mapping, Sequence

import pandas as pd

from modules.validator import validate_order


DOCUMENT_COLUMNS = [
    "document_name",
    "purchase_order_number",
    "customer",
    "processed_at",
    "status",
]
DOCUMENT_STATUSES = (
    "Needs Review",
    "Awaiting Approval",
    "Correction Required",
    "Approved",
    "Rejected",
)
LEGACY_ORGANIZATION_ID = "legacy-org"
_JSON_COLUMNS = (
    "original_ai_extraction_json",
    "base_reviewed_data_json",
    "reviewed_data_json",
    "validation_summary_json",
    "approved_revision_json",
)


class DocumentStoreError(RuntimeError):
    """Base exception for persistent document-store operations."""


class DuplicateDocumentError(DocumentStoreError):
    def __init__(self, existing_document_id: str) -> None:
        self.existing_document_id = existing_document_id
        super().__init__("This PDF has already been processed.")


class DocumentNotFoundError(DocumentStoreError):
    pass


class StaleRevisionError(DocumentStoreError):
    pass


class ApprovalError(DocumentStoreError):
    pass


def _default_data_directory() -> Path:
    override = os.environ.get("DOCUFLOW_DATA_DIR")
    if override:
        return Path(override).expanduser()

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "DocuFlowAI" / "data"

    return Path.home() / "AppData" / "Local" / "DocuFlowAI" / "data"


def get_database_path(database_path: str | Path | None = None) -> Path:
    if database_path is not None:
        return Path(database_path).expanduser()
    return _default_data_directory() / "docuflow.db"


def check_database_connection(database_path: str | Path | None = None) -> None:
    path = get_database_path(database_path)
    if not path.is_file():
        raise sqlite3.OperationalError("The DocuFlow database file is unavailable.")

    connection = sqlite3.connect(
        f"{path.resolve().as_uri()}?mode=ro",
        uri=True,
        timeout=1,
    )
    try:
        row = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'documents'"
        ).fetchone()
        if row is None:
            raise sqlite3.DatabaseError("The DocuFlow database schema is unavailable.")
    finally:
        connection.close()


# Kept for callers that display the default location. Runtime operations resolve
# the environment override on each call so tests can use isolated directories.
DEFAULT_DATABASE_PATH = get_database_path()


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _json_default(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if hasattr(value, "dict"):
        return value.dict()
    raise TypeError(f"Value of type {type(value).__name__} is not JSON serializable")


def _json_dumps(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=_json_default,
    )


def _json_loads(value: str | None, default: Any = None) -> Any:
    if value is None:
        return default
    return json.loads(value)


def _normalized_identity(value: Any) -> str:
    text = str(value or "").casefold()
    return "".join(character for character in text if character.isalnum())


@contextmanager
def _connection(
    database_path: str | Path | None = None,
) -> Generator[sqlite3.Connection, None, None]:
    path = get_database_path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 15000")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def _migrate_legacy_database(target: Path) -> None:
    legacy = Path(__file__).resolve().parents[1] / "data" / "docuflow.db"
    if target.exists() or not legacy.is_file() or legacy.resolve() == target.resolve():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(legacy)
    destination = sqlite3.connect(target)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()


def initialize_database(database_path: str | Path | None = None) -> Path:
    """Create or safely migrate the local schema and return its database path."""
    target = get_database_path(database_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    _migrate_legacy_database(target)

    with _connection(target) as connection:
        connection.execute("PRAGMA journal_mode = WAL")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS organizations (
                organization_id TEXT PRIMARY KEY,
                company_name TEXT NOT NULL,
                contact_email TEXT NOT NULL DEFAULT '',
                organization_code TEXT,
                logo_url TEXT,
                external_ai_enabled INTEGER NOT NULL DEFAULT 0
                    CHECK(external_ai_enabled IN (0, 1)),
                status TEXT NOT NULL DEFAULT 'active'
                    CHECK(status IN ('active', 'disabled')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin', 'client')),
                access_role TEXT,
                organization_id TEXT REFERENCES organizations(organization_id),
                employee_id TEXT UNIQUE,
                department TEXT NOT NULL DEFAULT '',
                designation TEXT NOT NULL DEFAULT '',
                manager_user_id TEXT REFERENCES users(user_id),
                profile_image TEXT,
                status TEXT NOT NULL DEFAULT 'active'
                    CHECK(status IN ('active', 'disabled')),
                must_change_password INTEGER NOT NULL DEFAULT 0
                    CHECK(must_change_password IN (0, 1)),
                created_at TEXT NOT NULL,
                last_login TEXT,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS ix_users_organization
                ON users(organization_id, status);
            CREATE TABLE IF NOT EXISTS organization_domains (
                domain TEXT PRIMARY KEY COLLATE NOCASE,
                organization_id TEXT NOT NULL REFERENCES organizations(organization_id)
                    ON DELETE CASCADE,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS ix_organization_domains_org
                ON organization_domains(organization_id, domain);
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                token_hash TEXT NOT NULL UNIQUE,
                csrf_hash TEXT NOT NULL,
                user_id TEXT NOT NULL REFERENCES users(user_id),
                expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                revoked_at TEXT
            );
            CREATE INDEX IF NOT EXISTS ix_sessions_user
                ON sessions(user_id, expires_at);
            CREATE TABLE IF NOT EXISTS audit_logs (
                audit_id TEXT PRIMARY KEY,
                user_id TEXT REFERENCES users(user_id),
                organization_id TEXT REFERENCES organizations(organization_id),
                action TEXT NOT NULL,
                resource_type TEXT NOT NULL,
                resource_id TEXT,
                occurred_at TEXT NOT NULL,
                result TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS ix_audit_org_time
                ON audit_logs(organization_id, occurred_at DESC);
            CREATE TABLE IF NOT EXISTS login_attempts (
                attempt_id INTEGER PRIMARY KEY AUTOINCREMENT,
                email_key TEXT NOT NULL,
                ip_key TEXT NOT NULL,
                attempted_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS ix_login_attempts_key_time
                ON login_attempts(email_key, ip_key, attempted_at);
            """
        )
        user_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(users)")
        }
        if "must_change_password" not in user_columns:
            connection.execute(
                "ALTER TABLE users ADD COLUMN must_change_password INTEGER NOT NULL DEFAULT 0"
            )
        for column, definition in {
            "access_role": "TEXT",
            "employee_id": "TEXT",
            "department": "TEXT NOT NULL DEFAULT ''",
            "designation": "TEXT NOT NULL DEFAULT ''",
            "manager_user_id": "TEXT",
            "profile_image": "TEXT",
        }.items():
            if column not in user_columns:
                connection.execute(f"ALTER TABLE users ADD COLUMN {column} {definition}")
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_users_employee_id "
            "ON users(employee_id) WHERE employee_id IS NOT NULL"
        )
        organization_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(organizations)")
        }
        for column, definition in {
            "organization_code": "TEXT",
            "logo_url": "TEXT",
            "external_ai_enabled": "INTEGER NOT NULL DEFAULT 0",
        }.items():
            if column not in organization_columns:
                connection.execute(
                    f"ALTER TABLE organizations ADD COLUMN {column} {definition}"
                )
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_organizations_code "
            "ON organizations(organization_code) WHERE organization_code IS NOT NULL"
        )
        now = _utc_now()
        connection.execute(
            """
            INSERT OR IGNORE INTO organizations
                (organization_id, company_name, contact_email, organization_code,
                 status, created_at, updated_at)
            VALUES (?, 'Legacy records', '', 'LEGACY', 'active', ?, ?)
            """,
            (LEGACY_ORGANIZATION_ID, now, now),
        )
        for organization_row in connection.execute(
            "SELECT organization_id, company_name FROM organizations "
            "WHERE organization_code IS NULL OR trim(organization_code) = ''"
        ).fetchall():
            base_code = "".join(
                character
                for character in str(organization_row["company_name"]).upper()
                if character.isalnum()
            )[:8] or "ORG"
            code = base_code
            suffix = 2
            while connection.execute(
                "SELECT 1 FROM organizations WHERE organization_code = ?",
                (code,),
            ).fetchone():
                code = f"{base_code[:max(1, 8 - len(str(suffix)))]}{suffix}"
                suffix += 1
            connection.execute(
                "UPDATE organizations SET organization_code = ? WHERE organization_id = ?",
                (code, organization_row["organization_id"]),
            )
        for user_row in connection.execute(
            """
            SELECT u.user_id, u.role, u.access_role, o.organization_code
            FROM users u LEFT JOIN organizations o USING (organization_id)
            WHERE u.employee_id IS NULL
            ORDER BY u.created_at, u.user_id
            """
        ).fetchall():
            role = str(user_row["access_role"] or user_row["role"])
            role_code = (
                "ADM" if role in {"admin", "super_admin", "organization_admin"}
                else "MGR" if role == "manager"
                else "OFF"
            )
            prefix = (
                f"{user_row['organization_code']}-{role_code}"
                if user_row["organization_code"]
                else f"PLAT-{role_code}"
            )
            next_number = int(
                connection.execute(
                    "SELECT COUNT(*) + 1 FROM users WHERE employee_id LIKE ?",
                    (f"{prefix}-%",),
                ).fetchone()[0]
            )
            employee_id = f"{prefix}-{next_number:03d}"
            while connection.execute(
                "SELECT 1 FROM users WHERE employee_id = ?",
                (employee_id,),
            ).fetchone():
                next_number += 1
                employee_id = f"{prefix}-{next_number:03d}"
            connection.execute(
                "UPDATE users SET employee_id = ? WHERE user_id = ?",
                (employee_id, user_row["user_id"]),
            )
        connection.execute(
            """
            INSERT OR IGNORE INTO organization_domains(domain, organization_id, created_at)
            SELECT lower(substr(u.email, instr(u.email, '@') + 1)),
                   u.organization_id, ?
            FROM users u
            WHERE u.organization_id IS NOT NULL
              AND u.organization_id = ?
              AND instr(u.email, '@') > 0
              AND NOT EXISTS (
                  SELECT 1 FROM users other
                  WHERE other.organization_id != u.organization_id
                    AND lower(substr(other.email, instr(other.email, '@') + 1)) =
                        lower(substr(u.email, instr(u.email, '@') + 1))
              )
            """,
            (now, LEGACY_ORGANIZATION_ID),
        )
        connection.execute(
            """
            INSERT OR IGNORE INTO organization_domains(domain, organization_id, created_at)
            SELECT lower(substr(email, instr(email, '@') + 1)),
                   MIN(organization_id), ?
            FROM users
            WHERE organization_id IS NOT NULL AND instr(email, '@') > 0
            GROUP BY lower(substr(email, instr(email, '@') + 1))
            HAVING COUNT(DISTINCT organization_id) = 1
            """,
            (now,),
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_name TEXT NOT NULL,
                purchase_order_number TEXT NOT NULL DEFAULT '',
                customer TEXT NOT NULL DEFAULT '',
                processed_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Needs Review'
            )
            """
        )
        existing = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(documents)").fetchall()
        }
        additions = {
            "document_id": "TEXT",
            "organization_id": f"TEXT NOT NULL DEFAULT '{LEGACY_ORGANIZATION_ID}'",
            "document_hash": "TEXT",
            "supplier_name": "TEXT",
            "currency": "TEXT",
            "purchase_order_date": "TEXT",
            "delivery_date": "TEXT",
            "delivery_address": "TEXT",
            "payment_terms": "TEXT",
            "original_ai_extraction_json": "TEXT",
            "latest_reviewed_data_json": "TEXT",
            "approved_revision_json": "TEXT",
            "current_revision_id": "TEXT",
            "approved_revision_id": "TEXT",
            "revision_number": "INTEGER NOT NULL DEFAULT 1",
            "parent_document_id": "TEXT",
            "po_number_normalized": "TEXT",
            "buyer_normalized": "TEXT",
            "created_at": "TEXT",
            "updated_at": "TEXT",
            "approval_timestamp": "TEXT",
            "pdf_reading_duration": "REAL",
            "ai_extraction_duration": "REAL",
            "review_elapsed_duration": "REAL",
            "total_workflow_duration": "REAL",
            "uploaded_by_user_id": "TEXT",
            "processed_by_user_id": "TEXT",
            "reviewed_by_user_id": "TEXT",
            "approved_by_user_id": "TEXT",
            "exported_by_user_id": "TEXT",
        }
        for column, definition in additions.items():
            if column not in existing:
                connection.execute(
                    f"ALTER TABLE documents ADD COLUMN {column} {definition}"
                )

        now = _utc_now()
        connection.execute(
            """
            UPDATE documents
            SET document_id = COALESCE(document_id, 'legacy-' || id),
                created_at = COALESCE(created_at, processed_at, ?),
                updated_at = COALESCE(updated_at, processed_at, ?),
                po_number_normalized = COALESCE(
                    po_number_normalized, lower(replace(replace(purchase_order_number, '-', ''), ' ', ''))
                ),
                buyer_normalized = COALESCE(
                    buyer_normalized, lower(replace(replace(customer, '-', ''), ' ', ''))
                )
            """,
            (now, now),
        )
        connection.execute(
            "UPDATE documents SET organization_id = ? WHERE organization_id IS NULL OR trim(organization_id) = ''",
            (LEGACY_ORGANIZATION_ID,),
        )

        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS document_events (
                event_id TEXT PRIMARY KEY,
                document_id TEXT NOT NULL REFERENCES documents(document_id),
                organization_id TEXT NOT NULL REFERENCES organizations(organization_id),
                user_id TEXT REFERENCES users(user_id),
                event_type TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                details_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE INDEX IF NOT EXISTS ix_document_events_document_time
                ON document_events(document_id, occurred_at DESC);
            CREATE INDEX IF NOT EXISTS ix_document_events_org_user_time
                ON document_events(organization_id, user_id, occurred_at DESC);
            CREATE UNIQUE INDEX IF NOT EXISTS ux_documents_document_id
                ON documents(document_id);
            CREATE INDEX IF NOT EXISTS ix_documents_processed_at
                ON documents(processed_at DESC);
            CREATE INDEX IF NOT EXISTS ix_documents_organization_processed
                ON documents(organization_id, processed_at DESC);
            CREATE INDEX IF NOT EXISTS ix_documents_business_identity
                ON documents(po_number_normalized, buyer_normalized);

            CREATE TABLE IF NOT EXISTS document_revisions (
                revision_id TEXT PRIMARY KEY,
                document_id TEXT NOT NULL REFERENCES documents(document_id),
                revision_number INTEGER NOT NULL,
                original_ai_extraction_json TEXT NOT NULL,
                base_reviewed_data_json TEXT NOT NULL,
                reviewed_data_json TEXT NOT NULL,
                validation_summary_json TEXT NOT NULL DEFAULT '{}',
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                approved_at TEXT,
                pdf_reading_duration REAL,
                ai_extraction_duration REAL,
                review_elapsed_duration REAL,
                total_workflow_duration REAL,
                UNIQUE(document_id, revision_number)
            );
            CREATE INDEX IF NOT EXISTS ix_revisions_document
                ON document_revisions(document_id, revision_number DESC);

            CREATE TABLE IF NOT EXISTS product_line_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id TEXT NOT NULL REFERENCES documents(document_id),
                revision_id TEXT NOT NULL REFERENCES document_revisions(revision_id),
                item_index INTEGER NOT NULL,
                item_number TEXT,
                product_description TEXT,
                quantity TEXT,
                unit_of_measure TEXT,
                unit_price TEXT,
                line_amount TEXT,
                UNIQUE(revision_id, item_index)
            );

            CREATE TABLE IF NOT EXISTS correction_history (
                correction_id TEXT PRIMARY KEY,
                document_id TEXT NOT NULL REFERENCES documents(document_id),
                revision_id TEXT NOT NULL REFERENCES document_revisions(revision_id),
                field_name TEXT NOT NULL,
                original_value_json TEXT,
                corrected_value_json TEXT,
                line_index INTEGER,
                corrected_at TEXT NOT NULL,
                UNIQUE(revision_id, field_name, original_value_json, corrected_value_json, line_index, corrected_at)
            );
            CREATE INDEX IF NOT EXISTS ix_corrections_document
                ON correction_history(document_id, corrected_at DESC);

            CREATE TABLE IF NOT EXISTS activity_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id TEXT NOT NULL REFERENCES documents(document_id),
                revision_id TEXT REFERENCES document_revisions(revision_id),
                event_type TEXT NOT NULL,
                summary TEXT NOT NULL,
                details_json TEXT NOT NULL DEFAULT '{}',
                occurred_at TEXT NOT NULL,
                event_key TEXT NOT NULL UNIQUE
            );
            CREATE INDEX IF NOT EXISTS ix_activity_document
                ON activity_history(document_id, occurred_at DESC);

            CREATE TABLE IF NOT EXISTS document_submissions (
                document_id TEXT PRIMARY KEY,
                organization_id TEXT NOT NULL REFERENCES organizations(organization_id),
                uploaded_by_user_id TEXT NOT NULL REFERENCES users(user_id),
                uploaded_by_employee_id TEXT,
                user_comment TEXT NOT NULL DEFAULT '',
                external_processing_authorized INTEGER NOT NULL DEFAULT 0
                    CHECK(external_processing_authorized IN (0, 1)),
                submitted_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS ix_submissions_org_time
                ON document_submissions(organization_id, submitted_at DESC);

            CREATE TABLE IF NOT EXISTS user_signatures (
                user_id TEXT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
                organization_id TEXT REFERENCES organizations(organization_id),
                image_data BLOB NOT NULL,
                mime_type TEXT NOT NULL CHECK(mime_type IN ('image/png', 'image/jpeg')),
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS organization_seals (
                organization_id TEXT PRIMARY KEY REFERENCES organizations(organization_id)
                    ON DELETE CASCADE,
                image_data BLOB NOT NULL,
                mime_type TEXT NOT NULL CHECK(mime_type IN ('image/png', 'image/jpeg')),
                updated_by_user_id TEXT NOT NULL REFERENCES users(user_id),
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS document_authorizations (
                authorization_id TEXT PRIMARY KEY,
                document_id TEXT NOT NULL REFERENCES documents(document_id),
                revision_id TEXT NOT NULL REFERENCES document_revisions(revision_id),
                organization_id TEXT NOT NULL REFERENCES organizations(organization_id),
                content_hash TEXT NOT NULL,
                authorized_by_user_id TEXT NOT NULL REFERENCES users(user_id),
                authorized_by_name TEXT NOT NULL,
                authorized_by_employee_id TEXT,
                authorized_by_role TEXT NOT NULL,
                authorization_method TEXT NOT NULL
                    CHECK(authorization_method IN ('employee_signature', 'company_seal', 'signature_and_seal')),
                status TEXT NOT NULL CHECK(status IN ('authorized', 'revoked')),
                user_comment TEXT NOT NULL DEFAULT '',
                signature_data BLOB,
                signature_mime_type TEXT,
                seal_data BLOB,
                seal_mime_type TEXT,
                authorized_at TEXT NOT NULL,
                revoked_at TEXT,
                revoked_by_user_id TEXT REFERENCES users(user_id),
                revocation_reason TEXT
            );
            CREATE INDEX IF NOT EXISTS ix_authorizations_document_time
                ON document_authorizations(document_id, authorized_at DESC);
            """
        )
        signature_columns = {
            row["name"]: row
            for row in connection.execute("PRAGMA table_info(user_signatures)")
        }
        if signature_columns["organization_id"]["notnull"]:
            connection.execute(
                """
                CREATE TABLE user_signatures_migrated (
                    user_id TEXT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
                    organization_id TEXT REFERENCES organizations(organization_id),
                    image_data BLOB NOT NULL,
                    mime_type TEXT NOT NULL CHECK(mime_type IN ('image/png', 'image/jpeg')),
                    updated_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                INSERT INTO user_signatures_migrated
                    (user_id, organization_id, image_data, mime_type, updated_at)
                SELECT user_id, organization_id, image_data, mime_type, updated_at
                FROM user_signatures
                """
            )
            connection.execute("DROP TABLE user_signatures")
            connection.execute(
                "ALTER TABLE user_signatures_migrated RENAME TO user_signatures"
            )
        submission_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(document_submissions)")
        }
        if "external_processing_authorized" not in submission_columns:
            connection.execute(
                "ALTER TABLE document_submissions ADD COLUMN "
                "external_processing_authorized INTEGER NOT NULL DEFAULT 0"
            )
        connection.execute("DROP INDEX IF EXISTS ux_documents_document_hash")
        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS ux_documents_org_hash
                ON documents(organization_id, document_hash)
                WHERE document_hash IS NOT NULL
            """
        )
        deferred_rows = connection.execute(
            "SELECT document_id FROM documents WHERE lower(trim(status)) = 'deferred'"
        ).fetchall()
        connection.execute(
            """
            UPDATE documents
            SET status = CASE lower(trim(status))
                WHEN 'needs review' THEN 'Needs Review'
                WHEN 'deferred' THEN 'Needs Review'
                WHEN 'awaiting approval' THEN 'Awaiting Approval'
                WHEN 'correction required' THEN 'Correction Required'
                WHEN 'approved' THEN 'Approved'
                WHEN 'rejected' THEN 'Rejected'
                ELSE status
            END
            """
        )
        for row in deferred_rows:
            _add_activity(
                connection,
                str(row["document_id"]),
                None,
                "legacy_status_migrated",
                "Legacy review status was migrated to Needs Review.",
                event_key=f"{row['document_id']}:legacy-status-migrated",
                occurred_at=now,
            )
    from modules.benchmark import initialize_benchmark_database

    initialize_benchmark_database(target)
    return target


def _ensure_database(database_path: str | Path | None) -> Path:
    path = get_database_path(database_path)
    if not path.is_file():
        initialize_database(path)
    return path


def _add_activity(
    connection: sqlite3.Connection,
    document_id: str,
    revision_id: str | None,
    event_type: str,
    summary: str,
    *,
    details: Mapping[str, Any] | None = None,
    event_key: str,
    occurred_at: str | None = None,
) -> None:
    connection.execute(
        """
        INSERT OR IGNORE INTO activity_history
            (document_id, revision_id, event_type, summary, details_json, occurred_at, event_key)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            document_id,
            revision_id,
            event_type,
            summary,
            _json_dumps(dict(details or {})),
            occurred_at or _utc_now(),
            event_key,
        ),
    )


def record_document_event(
    connection: sqlite3.Connection,
    *,
    document_id: str,
    organization_id: str,
    user_id: str,
    event_type: str,
    details: Mapping[str, Any] | None = None,
    occurred_at: str | None = None,
) -> None:
    connection.execute(
        """
        INSERT INTO document_events
            (event_id, document_id, organization_id, user_id, event_type,
             occurred_at, details_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(uuid.uuid4()),
            document_id,
            organization_id,
            user_id,
            event_type,
            occurred_at or _utc_now(),
            _json_dumps(dict(details or {})),
        ),
    )


def record_document_event_entry(
    *,
    document_id: str,
    organization_id: str,
    user_id: str,
    event_type: str,
    details: Mapping[str, Any] | None = None,
    database_path: str | Path | None = None,
) -> None:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        document = connection.execute(
            "SELECT 1 FROM documents WHERE document_id = ? AND organization_id = ?",
            (document_id, organization_id),
        ).fetchone()
        if document is None:
            raise DocumentNotFoundError("The purchase order was not found.")
        record_document_event(
            connection,
            document_id=document_id,
            organization_id=organization_id,
            user_id=user_id,
            event_type=event_type,
            details=details,
        )


def record_ai_approval_decision_entry(
    *,
    document_id: str,
    revision_id: str,
    organization_id: str,
    user_id: str,
    final_decision: str,
    manager_feedback_note: str | None = None,
    database_path: str | Path | None = None,
) -> bool:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        analyses = connection.execute(
            """
            SELECT event_id, occurred_at, details_json
            FROM document_events
            WHERE document_id = ? AND organization_id = ?
              AND event_type = 'ai_approval_analysis'
            ORDER BY occurred_at DESC, rowid DESC
            """,
            (document_id, organization_id),
        ).fetchall()
        analysis = next(
            (
                row
                for row in analyses
                if _json_loads(row["details_json"], {}).get("revision_id")
                == revision_id
            ),
            None,
        )
        if analysis is None:
            return False

        analysis_details = _json_loads(analysis["details_json"], {})
        recommendation = analysis_details.get("recommendation")
        recommendation_decisions = {
            "recommend_approval": "approved",
            "request_correction": "correction_requested",
            "recommend_rejection": "rejected",
        }
        expected_decision = recommendation_decisions.get(recommendation)
        details: dict[str, Any] = {
            "revision_id": revision_id,
            "analysis_event_id": analysis["event_id"],
            "recommendation": recommendation,
            "final_decision": final_decision,
            "manager_agreed_with_recommendation": (
                final_decision == expected_decision
                if expected_decision is not None
                else None
            ),
        }
        if manager_feedback_note:
            details["manager_feedback_note"] = manager_feedback_note[:2000]
        record_document_event(
            connection,
            document_id=document_id,
            organization_id=organization_id,
            user_id=user_id,
            event_type="ai_approval_decision",
            details=details,
        )
        return True


def save_document_submission(
    *,
    document_id: str,
    organization_id: str,
    uploaded_by_user_id: str,
    user_comment: str,
    external_processing_authorized: bool = False,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    if len(user_comment) > 1000:
        raise ValueError("User comments must not exceed 1,000 characters.")
    path = _ensure_database(database_path)
    submitted_at = _utc_now()
    with _connection(path) as connection:
        user = connection.execute(
            "SELECT organization_id, employee_id FROM users WHERE user_id = ? AND status = 'active'",
            (uploaded_by_user_id,),
        ).fetchone()
        if user is None or user["organization_id"] != organization_id:
            raise DocumentNotFoundError("The uploading employee is not in this organization.")
        if external_processing_authorized:
            organization_permission = connection.execute(
                "SELECT external_ai_enabled FROM organizations WHERE organization_id = ?",
                (organization_id,),
            ).fetchone()
            if organization_permission is None or not organization_permission[
                "external_ai_enabled"
            ]:
                raise ValueError(
                    "This organization has not permitted external AI processing."
                )
        connection.execute(
            """
            INSERT INTO document_submissions
                (document_id, organization_id, uploaded_by_user_id,
                 uploaded_by_employee_id, user_comment,
                 external_processing_authorized, submitted_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                document_id,
                organization_id,
                uploaded_by_user_id,
                user["employee_id"],
                user_comment,
                int(external_processing_authorized),
                submitted_at,
            ),
        )
    return {
        "document_id": document_id,
        "organization_id": organization_id,
        "uploaded_by_user_id": uploaded_by_user_id,
        "uploaded_by_employee_id": user["employee_id"],
        "user_comment": user_comment,
        "external_processing_authorized": external_processing_authorized,
        "submitted_at": submitted_at,
    }


def organization_external_ai_enabled(
    organization_id: str,
    database_path: str | Path | None = None,
) -> bool:
    with _connection(database_path) as connection:
        row = connection.execute(
            "SELECT external_ai_enabled FROM organizations WHERE organization_id = ?",
            (organization_id,),
        ).fetchone()
    return bool(row and row["external_ai_enabled"])


def set_organization_external_ai_enabled(
    organization_id: str,
    enabled: bool,
    database_path: str | Path | None = None,
) -> bool:
    with _connection(database_path) as connection:
        cursor = connection.execute(
            "UPDATE organizations SET external_ai_enabled = ?, updated_at = ? "
            "WHERE organization_id = ?",
            (int(enabled), _utc_now(), organization_id),
        )
        if cursor.rowcount != 1:
            raise DocumentNotFoundError("The organization was not found.")
    return enabled


def get_document_submission(
    document_id: str,
    database_path: str | Path | None = None,
    *,
    organization_id: str | None = None,
) -> dict[str, Any] | None:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        query = """
            SELECT s.*, u.full_name AS uploaded_by_name, u.email AS uploaded_by_email,
                   u.role AS uploaded_by_role, o.company_name AS organization_name,
                   o.organization_code
            FROM document_submissions s
            JOIN users u ON u.user_id = s.uploaded_by_user_id
            JOIN organizations o ON o.organization_id = s.organization_id
            WHERE s.document_id = ?
        """
        parameters: tuple[Any, ...] = (document_id,)
        if organization_id is not None:
            query += " AND s.organization_id = ?"
            parameters += (organization_id,)
        row = connection.execute(query, parameters).fetchone()
    return dict(row) if row else None


def get_user_signature(
    user_id: str,
    database_path: str | Path | None = None,
) -> dict[str, Any] | None:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        row = connection.execute(
            "SELECT * FROM user_signatures WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    return dict(row) if row else None


def save_user_signature(
    *,
    user_id: str,
    organization_id: str | None,
    image_data: bytes,
    mime_type: str,
    database_path: str | Path | None = None,
) -> None:
    if mime_type not in {"image/png", "image/jpeg"} or not image_data:
        raise ValueError("A PNG or JPG signature image is required.")
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        user = connection.execute(
            "SELECT organization_id, role FROM users WHERE user_id = ? AND status = 'active'",
            (user_id,),
        ).fetchone()
        global_admin = user is not None and user["role"] in {"admin", "super_admin"}
        if user is None or (
            (organization_id is None and not global_admin)
            or (
                organization_id is not None
                and user["organization_id"] != organization_id
            )
        ):
            raise DocumentNotFoundError("The employee account was not found.")
        connection.execute(
            """
            INSERT INTO user_signatures(user_id, organization_id, image_data, mime_type, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                organization_id = excluded.organization_id,
                image_data = excluded.image_data,
                mime_type = excluded.mime_type,
                updated_at = excluded.updated_at
            """,
            (user_id, organization_id, image_data, mime_type, _utc_now()),
        )


def delete_user_signature(
    user_id: str,
    database_path: str | Path | None = None,
) -> None:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        connection.execute("DELETE FROM user_signatures WHERE user_id = ?", (user_id,))


def get_organization_seal(
    organization_id: str,
    database_path: str | Path | None = None,
) -> dict[str, Any] | None:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        row = connection.execute(
            "SELECT * FROM organization_seals WHERE organization_id = ?",
            (organization_id,),
        ).fetchone()
    return dict(row) if row else None


def save_organization_seal(
    *,
    organization_id: str,
    updated_by_user_id: str,
    image_data: bytes,
    mime_type: str,
    database_path: str | Path | None = None,
) -> None:
    if mime_type not in {"image/png", "image/jpeg"} or not image_data:
        raise ValueError("A PNG or JPG company seal image is required.")
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        connection.execute(
            """
            INSERT INTO organization_seals
                (organization_id, image_data, mime_type, updated_by_user_id, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(organization_id) DO UPDATE SET
                image_data = excluded.image_data,
                mime_type = excluded.mime_type,
                updated_by_user_id = excluded.updated_by_user_id,
                updated_at = excluded.updated_at
            """,
            (organization_id, image_data, mime_type, updated_by_user_id, _utc_now()),
        )


def delete_organization_seal(
    organization_id: str,
    database_path: str | Path | None = None,
) -> None:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        connection.execute(
            "DELETE FROM organization_seals WHERE organization_id = ?",
            (organization_id,),
        )


def _authorization_content_hash(
    document_hash: str | None,
    revision: sqlite3.Row | Mapping[str, Any],
) -> str:
    payload = "\0".join(
        (
            str(document_hash or ""),
            str(revision["revision_id"]),
            str(revision["reviewed_data_json"]),
            str(revision["validation_summary_json"]),
        )
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def get_document_authorizations(
    document_id: str,
    database_path: str | Path | None = None,
    *,
    organization_id: str | None = None,
) -> list[dict[str, Any]]:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        query = """
            SELECT a.*, revoked.full_name AS revoked_by_name
            FROM document_authorizations a
            LEFT JOIN users revoked ON revoked.user_id = a.revoked_by_user_id
            WHERE a.document_id = ?
        """
        parameters: tuple[Any, ...] = (document_id,)
        if organization_id is not None:
            query += " AND a.organization_id = ?"
            parameters += (organization_id,)
        query += " ORDER BY a.authorized_at, a.rowid"
        rows = connection.execute(query, parameters).fetchall()
    return [dict(row) for row in rows]


def current_document_authorization(
    document_id: str,
    database_path: str | Path | None = None,
    *,
    organization_id: str | None = None,
) -> dict[str, Any] | None:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        query = "SELECT * FROM documents WHERE document_id = ?"
        parameters: tuple[Any, ...] = (document_id,)
        if organization_id is not None:
            query += " AND organization_id = ?"
            parameters += (organization_id,)
        document = connection.execute(query, parameters).fetchone()
        if document is None:
            return None
        row = connection.execute(
            """
            SELECT * FROM document_authorizations
            WHERE document_id = ? AND organization_id = ?
            ORDER BY (status = 'authorized') DESC, authorized_at DESC, rowid DESC
            LIMIT 1
            """,
            (document_id, document["organization_id"]),
        ).fetchone()
        if row is None:
            return None
        authorization = dict(row)
        revision = connection.execute(
            "SELECT * FROM document_revisions WHERE revision_id = ? AND document_id = ?",
            (document["current_revision_id"], document_id),
        ).fetchone()
        if (
            authorization["status"] == "authorized"
            and (
                revision is None
                or authorization["revision_id"] != document["current_revision_id"]
                or authorization["content_hash"]
                != _authorization_content_hash(document["document_hash"], revision)
            )
        ):
            authorization["status"] = "revoked"
        return authorization


def _field_values(reviewed_data: Mapping[str, Any]) -> tuple[str, str, str]:
    purchase_order_number = str(reviewed_data.get("purchase_order_number") or "")
    customer = str(
        reviewed_data.get("buyer_customer_name")
        or reviewed_data.get("buyer_name")
        or ""
    )
    supplier = str(reviewed_data.get("supplier_name") or "")
    return purchase_order_number, customer, supplier


def _sync_document_fields(
    connection: sqlite3.Connection,
    document_id: str,
    reviewed_data: Mapping[str, Any],
    *,
    status: str | None = None,
    updated_at: str | None = None,
) -> None:
    purchase_order_number, customer, supplier = _field_values(reviewed_data)
    values = (
        purchase_order_number,
        customer,
        supplier or None,
        reviewed_data.get("currency"),
        reviewed_data.get("purchase_order_date"),
        reviewed_data.get("delivery_date"),
        reviewed_data.get("delivery_address"),
        reviewed_data.get("payment_terms"),
        _normalized_identity(purchase_order_number),
        _normalized_identity(customer),
        _json_dumps(dict(reviewed_data)),
        updated_at or _utc_now(),
    )
    status_clause = ", status = ?" if status is not None else ""
    params: tuple[Any, ...] = values
    if status is not None:
        params += (status,)
    params += (document_id,)
    connection.execute(
        f"""
        UPDATE documents
        SET purchase_order_number = ?, customer = ?, supplier_name = ?, currency = ?,
            purchase_order_date = ?, delivery_date = ?, delivery_address = ?,
            payment_terms = ?, po_number_normalized = ?, buyer_normalized = ?,
            latest_reviewed_data_json = ?, updated_at = ?{status_clause}
        WHERE document_id = ?
        """,
        params,
    )


def _replace_line_items(
    connection: sqlite3.Connection,
    document_id: str,
    revision_id: str,
    reviewed_data: Mapping[str, Any],
) -> None:
    connection.execute(
        "DELETE FROM product_line_items WHERE revision_id = ?", (revision_id,)
    )
    line_items = reviewed_data.get("line_items") or []
    if not isinstance(line_items, Sequence) or isinstance(line_items, (str, bytes)):
        raise ValueError("Line items must be a list.")
    rows = []
    for index, item in enumerate(line_items):
        if not isinstance(item, Mapping):
            raise ValueError("Each line item must be an object.")
        rows.append(
            (
                document_id,
                revision_id,
                index,
                item.get("item_number"),
                item.get("product_description"),
                None if item.get("quantity") in (None, "") else str(item["quantity"]),
                item.get("unit_of_measure"),
                None if item.get("unit_price") in (None, "") else str(item["unit_price"]),
                None if item.get("line_amount") in (None, "") else str(item["line_amount"]),
            )
        )
    connection.executemany(
        """
        INSERT INTO product_line_items
            (document_id, revision_id, item_index, item_number, product_description,
             quantity, unit_of_measure, unit_price, line_amount)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


def _insert_revision(
    connection: sqlite3.Connection,
    *,
    revision_id: str,
    document_id: str,
    revision_number: int,
    original_ai_extraction: Mapping[str, Any],
    base_reviewed_data: Mapping[str, Any],
    reviewed_data: Mapping[str, Any],
    validation_summary: Mapping[str, Any] | None,
    status: str,
    created_at: str,
    timings: Mapping[str, Any] | None = None,
) -> None:
    timings = timings or {}
    connection.execute(
        """
        INSERT INTO document_revisions (
            revision_id, document_id, revision_number, original_ai_extraction_json,
            base_reviewed_data_json, reviewed_data_json, validation_summary_json,
            status, created_at, updated_at, pdf_reading_duration,
            ai_extraction_duration, review_elapsed_duration, total_workflow_duration
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            revision_id,
            document_id,
            revision_number,
            _json_dumps(dict(original_ai_extraction)),
            _json_dumps(dict(base_reviewed_data)),
            _json_dumps(dict(reviewed_data)),
            _json_dumps(dict(validation_summary or {})),
            status,
            created_at,
            created_at,
            timings.get("pdf_reading_duration"),
            timings.get("ai_extraction_duration"),
            timings.get("review_elapsed_duration"),
            timings.get("total_workflow_duration"),
        ),
    )
    _replace_line_items(connection, document_id, revision_id, reviewed_data)


def _duplicate_hash_id(
    connection: sqlite3.Connection,
    document_hash: str,
    organization_id: str | None = None,
) -> str | None:
    query = "SELECT document_id FROM documents WHERE document_hash = ?"
    parameters: tuple[Any, ...] = (document_hash,)
    if organization_id is not None:
        query += " AND organization_id = ?"
        parameters += (organization_id,)
    row = connection.execute(query, parameters).fetchone()
    return str(row["document_id"]) if row else None


def create_document_record(
    *,
    document_id: str,
    revision_id: str,
    document_name: str,
    document_hash: str,
    original_ai_extraction: Mapping[str, Any],
    reviewed_data: Mapping[str, Any],
    validation_summary: Mapping[str, Any] | None = None,
    timings: Mapping[str, Any] | None = None,
    parent_document_id: str | None = None,
    organization_id: str = LEGACY_ORGANIZATION_ID,
    uploaded_by_user_id: str | None = None,
    processed_by_user_id: str | None = None,
    processing_metadata: Mapping[str, Any] | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    """Persist an extracted document and its first immutable revision."""
    if not document_hash or len(document_hash) != 64:
        raise ValueError("A SHA-256 document hash is required.")
    if parent_document_id and get_document(
        parent_document_id, database_path, organization_id=organization_id
    ) is None:
        raise DocumentNotFoundError("The selected source purchase order was not found.")

    path = _ensure_database(database_path)
    now = _utc_now()
    po_number, buyer_name, _ = _field_values(reviewed_data)
    with _connection(path) as connection:
        existing = _duplicate_hash_id(connection, document_hash, organization_id)
        if existing:
            raise DuplicateDocumentError(existing)
        connection.execute(
            """
            INSERT INTO documents (
                document_id, organization_id, document_name, document_hash, purchase_order_number,
                customer, processed_at, status, original_ai_extraction_json,
                latest_reviewed_data_json, current_revision_id, revision_number,
                parent_document_id, po_number_normalized, buyer_normalized,
                created_at, updated_at, pdf_reading_duration,
                ai_extraction_duration, review_elapsed_duration,
                total_workflow_duration, uploaded_by_user_id, processed_by_user_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'Needs Review', ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                document_id,
                organization_id,
                document_name,
                document_hash,
                po_number,
                buyer_name,
                now,
                _json_dumps(dict(original_ai_extraction)),
                _json_dumps(dict(reviewed_data)),
                revision_id,
                parent_document_id,
                _normalized_identity(po_number),
                _normalized_identity(buyer_name),
                now,
                now,
                (timings or {}).get("pdf_reading_duration"),
                (timings or {}).get("ai_extraction_duration"),
                (timings or {}).get("review_elapsed_duration"),
                (timings or {}).get("total_workflow_duration"),
                uploaded_by_user_id,
                processed_by_user_id,
            ),
        )
        _insert_revision(
            connection,
            revision_id=revision_id,
            document_id=document_id,
            revision_number=1,
            original_ai_extraction=original_ai_extraction,
            base_reviewed_data=reviewed_data,
            reviewed_data=reviewed_data,
            validation_summary=validation_summary,
            status="Needs Review",
            created_at=now,
            timings=timings,
        )
        _sync_document_fields(
            connection,
            document_id,
            reviewed_data,
            status="Needs Review",
            updated_at=now,
        )
        _add_activity(
            connection,
            document_id,
            revision_id,
            "document_processed",
            "Purchase order extracted and added to review.",
            details={"revision_number": 1},
            event_key=f"{document_id}:processed:{revision_id}",
            occurred_at=now,
        )
        if uploaded_by_user_id:
            record_document_event(
                connection,
                document_id=document_id,
                organization_id=organization_id,
                user_id=uploaded_by_user_id,
                event_type="uploaded",
                occurred_at=now,
            )
        if processed_by_user_id:
            record_document_event(
                connection,
                document_id=document_id,
                organization_id=organization_id,
                user_id=processed_by_user_id,
                event_type="processed",
                occurred_at=now,
            )
        if processing_metadata and (processed_by_user_id or uploaded_by_user_id):
            record_document_event(
                connection,
                document_id=document_id,
                organization_id=organization_id,
                user_id=processed_by_user_id or uploaded_by_user_id or "",
                event_type="ai_processing_metadata",
                details=processing_metadata,
                occurred_at=now,
            )
        if parent_document_id:
            _add_activity(
                connection,
                document_id,
                revision_id,
                "revised_purchase_order",
                "Purchase order was explicitly added as a revised document.",
                details={"source_document_id": parent_document_id},
                event_key=f"{document_id}:parent:{parent_document_id}",
                occurred_at=now,
            )
    return get_document(document_id, path, organization_id=organization_id) or {}


def _insert_corrections(
    connection: sqlite3.Connection,
    document_id: str,
    revision_id: str,
    corrections: Sequence[Mapping[str, Any]],
) -> None:
    for correction in corrections:
        field_name = str(correction.get("field") or correction.get("field_name") or "")
        if not field_name:
            continue
        original_value = correction.get("original_value", correction.get("original"))
        corrected_value = correction.get("corrected_value", correction.get("corrected"))
        line_index = correction.get("line_index", correction.get("line_number"))
        corrected_at = str(correction.get("timestamp") or _utc_now())
        original_json = _json_dumps(original_value)
        corrected_json = _json_dumps(corrected_value)
        identity = hashlib.sha256(
            _json_dumps(
                [
                    revision_id,
                    field_name,
                    original_value,
                    corrected_value,
                    line_index,
                    corrected_at,
                ]
            ).encode("utf-8")
        ).hexdigest()
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO correction_history (
                correction_id, document_id, revision_id, field_name,
                original_value_json, corrected_value_json, line_index, corrected_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                identity,
                document_id,
                revision_id,
                field_name,
                original_json,
                corrected_json,
                line_index,
                corrected_at,
            ),
        )
        if cursor.rowcount:
            _add_activity(
                connection,
                document_id,
                revision_id,
                "field_corrected",
                "A purchase order field was corrected.",
                details={"field": field_name, "line_index": line_index},
                event_key=f"{identity}:correction",
                occurred_at=corrected_at,
            )


def save_document_review(
    *,
    document_id: str,
    expected_revision_id: str,
    original_ai_extraction: Mapping[str, Any],
    reviewed_data: Mapping[str, Any],
    validation_summary: Mapping[str, Any],
    corrections: Sequence[Mapping[str, Any]] = (),
    timings: Mapping[str, Any] | None = None,
    organization_id: str | None = None,
    reviewer_user_id: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    """Save a review atomically, starting a new revision after a decision."""
    path = _ensure_database(database_path)
    now = _utc_now()
    timings = timings or {}
    with _connection(path) as connection:
        document_query = "SELECT * FROM documents WHERE document_id = ?"
        document_parameters: tuple[Any, ...] = (document_id,)
        if organization_id is not None:
            document_query += " AND organization_id = ?"
            document_parameters += (organization_id,)
        document = connection.execute(
            document_query, document_parameters
        ).fetchone()
        if document is None:
            raise DocumentNotFoundError(f"Document {document_id!r} was not found.")
        if document["current_revision_id"] != expected_revision_id:
            raise StaleRevisionError(
                "This purchase order changed in another session. Reload it before editing."
            )
        revision = connection.execute(
            "SELECT * FROM document_revisions WHERE revision_id = ?",
            (expected_revision_id,),
        ).fetchone()
        if revision is None:
            raise DocumentNotFoundError("The active revision was not found.")

        reviewed_json = _json_dumps(dict(reviewed_data))
        changed = reviewed_json != revision["reviewed_data_json"]
        previous_validation = _json_loads(revision["validation_summary_json"], {})
        validation_changed = previous_validation != dict(validation_summary)
        version_changed = changed or validation_changed
        revision_id = expected_revision_id
        revision_number = int(revision["revision_number"])
        status = str(document["status"])

        if version_changed:
            revoked = connection.execute(
                """
                UPDATE document_authorizations
                SET status = 'revoked', revoked_at = ?, revoked_by_user_id = ?,
                    revocation_reason = 'Document information changed after authorization'
                WHERE document_id = ? AND status = 'authorized'
                """,
                (now, reviewer_user_id, document_id),
            ).rowcount
            if revoked:
                _add_activity(
                    connection,
                    document_id,
                    expected_revision_id,
                    "authorization_revoked",
                    "Document information changed; prior authorization was revoked.",
                    details={"reason": "document_content_changed"},
                    event_key=f"{document_id}:authorization-invalidated:{expected_revision_id}:{uuid.uuid4()}",
                    occurred_at=now,
                )
                if reviewer_user_id:
                    record_document_event(
                        connection,
                        document_id=document_id,
                        organization_id=str(document["organization_id"]),
                        user_id=reviewer_user_id,
                        event_type="authorization_revoked",
                        details={"reason": "document_content_changed"},
                        occurred_at=now,
                    )

        if version_changed and status in {"Approved", "Rejected"}:
            revision_id = str(uuid.uuid4())
            revision_number += 1
            previous_data = _json_loads(revision["reviewed_data_json"], {})
            _insert_revision(
                connection,
                revision_id=revision_id,
                document_id=document_id,
                revision_number=revision_number,
                original_ai_extraction=original_ai_extraction,
                base_reviewed_data=previous_data,
                reviewed_data=reviewed_data,
                validation_summary=validation_summary,
                status="Needs Review",
                created_at=now,
                timings=timings,
            )
            status = "Needs Review"
            connection.execute(
                """
                UPDATE documents
                SET current_revision_id = ?, revision_number = ?, status = ?, updated_at = ?,
                    approved_revision_id = NULL, approved_revision_json = NULL,
                    approval_timestamp = NULL, approved_by_user_id = NULL
                WHERE document_id = ?
                """,
                (revision_id, revision_number, status, now, document_id),
            )
            event_type = (
                "approval_invalidated"
                if document["status"] == "Approved"
                else "review_reopened"
            )
            summary = (
                "An approved purchase order was edited; the new revision needs review."
                if document["status"] == "Approved"
                else "A rejected purchase order was edited and needs review."
            )
            _add_activity(
                connection,
                document_id,
                revision_id,
                event_type,
                summary,
                details={
                    "previous_revision_id": expected_revision_id,
                    "revision_number": revision_number,
                },
                event_key=f"{document_id}:{event_type}:{expected_revision_id}:{revision_id}",
                occurred_at=now,
            )
        elif changed:
            connection.execute(
                """
                UPDATE document_revisions
                SET reviewed_data_json = ?, validation_summary_json = ?,
                    updated_at = ?, pdf_reading_duration = ?,
                    ai_extraction_duration = ?, review_elapsed_duration = ?,
                    total_workflow_duration = ?
                WHERE revision_id = ?
                """,
                (
                    reviewed_json,
                    _json_dumps(dict(validation_summary)),
                    now,
                    timings.get("pdf_reading_duration"),
                    timings.get("ai_extraction_duration"),
                    timings.get("review_elapsed_duration"),
                    timings.get("total_workflow_duration"),
                    revision_id,
                ),
            )
        elif validation_changed:
            connection.execute(
                """
                UPDATE document_revisions
                SET validation_summary_json = ?, updated_at = ?
                WHERE revision_id = ?
                """,
                (_json_dumps(dict(validation_summary)), now, revision_id),
            )

        if changed and not (
            document["status"] in {"Approved", "Rejected"}
            and revision_id != expected_revision_id
        ):
            _replace_line_items(connection, document_id, revision_id, reviewed_data)
        if changed:
            _sync_document_fields(
                connection,
                document_id,
                reviewed_data,
                status=(
                    status
                    if document["status"] not in {"Approved", "Rejected"}
                    else None
                ),
                updated_at=now,
            )
        _insert_corrections(connection, document_id, revision_id, corrections)
        if reviewer_user_id:
            status = (
                "Correction Required"
                if int(validation_summary.get("error_count") or 0) > 0
                else "Awaiting Approval"
            )
            connection.execute(
                """
                UPDATE documents
                SET reviewed_by_user_id = ?, status = ?, updated_at = ?
                WHERE document_id = ?
                """,
                (reviewer_user_id, status, now, document_id),
            )
            connection.execute(
                "UPDATE document_revisions SET status = ? WHERE revision_id = ?",
                (status, revision_id),
            )
            record_document_event(
                connection,
                document_id=document_id,
                organization_id=str(document["organization_id"]),
                user_id=reviewer_user_id,
                event_type="reviewed",
                details={"revision_id": revision_id, "status": status},
                occurred_at=now,
            )
        elif version_changed and document["reviewed_by_user_id"]:
            status = (
                "Correction Required"
                if int(validation_summary.get("error_count") or 0) > 0
                else "Needs Review"
            )
            connection.execute(
                """
                UPDATE documents
                SET reviewed_by_user_id = NULL, status = ?, updated_at = ?
                WHERE document_id = ?
                """,
                (status, now, document_id),
            )
            connection.execute(
                "UPDATE document_revisions SET status = ? WHERE revision_id = ?",
                (status, revision_id),
            )
            _add_activity(
                connection,
                document_id,
                revision_id,
                "review_invalidated",
                "Purchase order content changed after review; a new review is required.",
                details={
                    "previous_reviewer_user_id": document["reviewed_by_user_id"],
                },
                event_key=f"{document_id}:review-invalidated:{revision_id}:{uuid.uuid4()}",
                occurred_at=now,
            )
        _add_activity(
            connection,
            document_id,
            revision_id,
            "validation_completed",
            "Purchase order validation was completed.",
            details={
                "error_count": int(validation_summary.get("error_count") or 0),
                "warning_count": int(validation_summary.get("warning_count") or 0),
            },
            event_key=(
                f"{document_id}:validation:{revision_id}:"
                f"{hashlib.sha256(_json_dumps(dict(validation_summary)).encode()).hexdigest()}"
            ),
            occurred_at=now,
        )
        connection.execute(
            """
            UPDATE document_revisions
            SET reviewed_data_json = ?, validation_summary_json = ?
            WHERE revision_id = ?
            """,
            (
                reviewed_json,
                _json_dumps(dict(validation_summary)),
                revision_id,
            ),
        )
        _replace_line_items(connection, document_id, revision_id, reviewed_data)
        for column, key in (
            ("pdf_reading_duration", "pdf_reading_duration"),
            ("ai_extraction_duration", "ai_extraction_duration"),
            ("review_elapsed_duration", "review_elapsed_duration"),
            ("total_workflow_duration", "total_workflow_duration"),
        ):
            if key in timings:
                connection.execute(
                    f"UPDATE documents SET {column} = ? WHERE document_id = ?",
                    (timings[key], document_id),
                )
                connection.execute(
                    f"UPDATE document_revisions SET {column} = ? WHERE revision_id = ?",
                    (timings[key], revision_id),
                )
    return {
        "revision_id": revision_id,
        "revision_number": revision_number,
        "status": status,
        "revision_created": revision_id != expected_revision_id,
    }


def approve_document(
    *,
    document_id: str,
    revision_id: str,
    employee_name: str,
    validation_summary: Mapping[str, Any],
    employee_confirmed: bool,
    warnings_acknowledged: bool,
    organization_id: str | None = None,
    approved_by_user_id: str | None = None,
    authorization: Mapping[str, Any] | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    path = _ensure_database(database_path)
    if not employee_name.strip():
        raise ApprovalError("Enter your name to record who approved this purchase order.")
    if not employee_confirmed:
        raise ApprovalError("Confirm that you checked the details against the PDF.")
    if int(validation_summary.get("error_count") or 0) > 0:
        raise ApprovalError("Resolve blocking validation issues before approving.")
    if authorization is None:
        raise ApprovalError(
            "Authenticated authorization, consent, and password verification are required."
        )
    now = _utc_now()
    with _connection(path) as connection:
        document_query = "SELECT * FROM documents WHERE document_id = ?"
        document_parameters: tuple[Any, ...] = (document_id,)
        if organization_id is not None:
            document_query += " AND organization_id = ?"
            document_parameters += (organization_id,)
        document = connection.execute(
            document_query, document_parameters
        ).fetchone()
        revision = connection.execute(
            "SELECT * FROM document_revisions WHERE revision_id = ? AND document_id = ?",
            (revision_id, document_id),
        ).fetchone()
        if document is None or revision is None:
            raise DocumentNotFoundError("The purchase order or revision was not found.")
        if document["current_revision_id"] != revision_id:
            raise StaleRevisionError("Only the current revision can be approved.")
        if document["status"] not in {"Needs Review", "Awaiting Approval"}:
            raise ApprovalError("Only a purchase order needing review can be approved.")
        if not document["reviewed_by_user_id"]:
            raise ApprovalError("A human review must be saved before authorization.")
        reviewed_data = _json_loads(revision["reviewed_data_json"], {})
        current_validation = validate_order(
            reviewed_data,
            document_hash=document["document_hash"],
        )
        if current_validation.errors:
            issue = current_validation.errors[0]
            raise ApprovalError(
                f"Resolve the blocking {issue.field_name.replace('_', ' ')} issue before approving: "
                f"{issue.explanation}"
            )
        if current_validation.warnings and not warnings_acknowledged:
            raise ApprovalError("Review and acknowledge the outstanding warnings.")
        stored_validation = _json_loads(revision["validation_summary_json"], {})
        if int(stored_validation.get("error_count") or 0) > 0:
            raise ApprovalError("Resolve blocking validation issues before approving.")
        if int(stored_validation.get("warning_count") or 0) > 0 and not warnings_acknowledged:
            raise ApprovalError("Review and acknowledge the outstanding warnings.")
        if stored_validation.get("status") not in {"checks_passed", "needs_attention"}:
            raise ApprovalError("Complete financial validation before authorizing.")
        method = str(authorization.get("method") or "")
        if method not in {
            "employee_signature",
            "company_seal",
            "signature_and_seal",
        }:
            raise ApprovalError("Choose a supported authorization method.")
        uses_signature = method in {"employee_signature", "signature_and_seal"}
        uses_seal = method in {"company_seal", "signature_and_seal"}
        signature_data = authorization.get("signature_data")
        seal_data = authorization.get("seal_data")
        if uses_signature and not signature_data:
            raise ApprovalError("Save your employee signature before authorizing.")
        if uses_seal and not seal_data:
            raise ApprovalError("The organization has no registered company seal.")
        if not authorization.get("signature_consent"):
            raise ApprovalError(
                "Explicit consent is required to apply the selected authorization."
            )
        authorized_by_user_id = str(
            authorization.get("authorized_by_user_id") or approved_by_user_id or ""
        )
        authorized_by_name = str(authorization.get("authorized_by_name") or "").strip()
        if (
            not authorized_by_user_id
            or not authorized_by_name
            or authorized_by_user_id != approved_by_user_id
        ):
            raise ApprovalError("The authenticated approver identity is required.")
        approver = connection.execute(
            """
            SELECT user_id, full_name, role, access_role, organization_id,
                   employee_id, manager_user_id, status
            FROM users WHERE user_id = ?
            """,
            (authorized_by_user_id,),
        ).fetchone()
        if approver is None or approver["status"] != "active":
            raise ApprovalError("The authenticated approver account is unavailable.")
        approver_role = str(approver["access_role"] or approver["role"])
        if approver_role not in {
            "manager",
            "organization_admin",
            "admin",
            "super_admin",
        }:
            raise ApprovalError("Your role cannot approve purchase orders.")
        if authorized_by_name != str(approver["full_name"]):
            raise ApprovalError("The approver name must match the authenticated account.")
        global_admin = approver_role in {"admin", "super_admin"}
        if not global_admin and approver["organization_id"] != document["organization_id"]:
            raise ApprovalError("The approver does not belong to this organization.")
        if approver_role == "manager" and document["uploaded_by_user_id"] != authorized_by_user_id:
            organization_employee = connection.execute(
                """
                SELECT 1 FROM users
                WHERE user_id = ? AND organization_id = ? AND role = 'client'
                """,
                (
                    document["uploaded_by_user_id"],
                    document["organization_id"],
                ),
            ).fetchone()
            if organization_employee is None:
                raise ApprovalError("The document uploader does not belong to this organization.")
        submission = connection.execute(
            "SELECT user_comment FROM document_submissions WHERE document_id = ?",
            (document_id,),
        ).fetchone()
        authorization_id = str(uuid.uuid4())
        authorization_hash = _authorization_content_hash(
            document["document_hash"],
            revision,
        )
        superseded = connection.execute(
            """
            UPDATE document_authorizations
            SET status = 'revoked', revoked_at = ?, revoked_by_user_id = ?,
                revocation_reason = 'Superseded by a new authorization'
            WHERE document_id = ? AND status = 'authorized'
            """,
            (now, authorized_by_user_id, document_id),
        ).rowcount
        if superseded:
            _add_activity(
                connection,
                document_id,
                revision_id,
                "authorization_revoked",
                "Previous document authorization was superseded.",
                details={"reason": "superseded_by_new_authorization"},
                event_key=f"{document_id}:authorization-superseded:{authorization_id}",
                occurred_at=now,
            )
            record_document_event(
                connection,
                document_id=document_id,
                organization_id=str(document["organization_id"]),
                user_id=authorized_by_user_id,
                event_type="authorization_revoked",
                details={"reason": "superseded_by_new_authorization"},
                occurred_at=now,
            )
        connection.execute(
            """
            INSERT INTO document_authorizations (
                authorization_id, document_id, revision_id, organization_id,
                content_hash, authorized_by_user_id, authorized_by_name,
                authorized_by_employee_id, authorized_by_role,
                authorization_method, status, user_comment, signature_data,
                signature_mime_type, seal_data, seal_mime_type, authorized_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'authorized', ?, ?, ?, ?, ?, ?)
            """,
            (
                authorization_id,
                document_id,
                revision_id,
                str(document["organization_id"]),
                authorization_hash,
                authorized_by_user_id,
                authorized_by_name,
                approver["employee_id"],
                approver_role,
                method,
                str(submission["user_comment"] or "") if submission else "",
                signature_data if uses_signature else None,
                authorization.get("signature_mime_type") if uses_signature else None,
                seal_data if uses_seal else None,
                authorization.get("seal_mime_type") if uses_seal else None,
                now,
            ),
        )
        _add_activity(
            connection,
            document_id,
            revision_id,
            "document_authorized",
            "Purchase order authorization was recorded after human review.",
            details={"authorization_method": method},
            event_key=f"{document_id}:authorized:{authorization_id}",
            occurred_at=now,
        )
        record_document_event(
            connection,
            document_id=document_id,
            organization_id=str(document["organization_id"]),
            user_id=authorized_by_user_id,
            event_type="authorized",
            details={
                "revision_id": revision_id,
                "authorization_id": authorization_id,
                "authorization_method": method,
            },
            occurred_at=now,
        )
        approved_data_json = revision["reviewed_data_json"]
        connection.execute(
            """
            UPDATE documents
            SET status = 'Approved', approved_revision_id = ?,
                approved_revision_json = ?, approval_timestamp = ?,
                updated_at = ?, approved_by_user_id = ?
            WHERE document_id = ? AND (? IS NULL OR organization_id = ?)
            """,
            (
                revision_id,
                approved_data_json,
                now,
                now,
                approved_by_user_id,
                document_id,
                organization_id,
                organization_id,
            ),
        )
        connection.execute(
            """
            UPDATE document_revisions SET status = 'Approved', approved_at = ?
            WHERE revision_id = ?
            """,
            (now, revision_id),
        )
        _add_activity(
            connection,
            document_id,
            revision_id,
            "approved",
            "Purchase order approved after human review.",
            details={
                "employee_name": employee_name,
                "revision_number": int(revision["revision_number"]),
            },
            event_key=f"{document_id}:approved:{revision_id}",
            occurred_at=now,
        )
        if approved_by_user_id:
            record_document_event(
                connection,
                document_id=document_id,
                organization_id=str(document["organization_id"]),
                user_id=approved_by_user_id,
                event_type="approved",
                details={"revision_id": revision_id},
                occurred_at=now,
            )
    return get_document(document_id, path, organization_id=organization_id) or {}


def revoke_document_authorization(
    *,
    document_id: str,
    revision_id: str,
    revoked_by_user_id: str,
    reason: str,
    organization_id: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    path = _ensure_database(database_path)
    now = _utc_now()
    with _connection(path) as connection:
        query = "SELECT * FROM documents WHERE document_id = ?"
        parameters: tuple[Any, ...] = (document_id,)
        if organization_id is not None:
            query += " AND organization_id = ?"
            parameters += (organization_id,)
        document = connection.execute(query, parameters).fetchone()
        if document is None:
            raise DocumentNotFoundError("The purchase order was not found.")
        if document["current_revision_id"] != revision_id:
            raise StaleRevisionError("Only the current revision authorization can be revoked.")
        authorization = connection.execute(
            """
            SELECT * FROM document_authorizations
            WHERE document_id = ? AND revision_id = ? AND status = 'authorized'
            ORDER BY authorized_at DESC, rowid DESC
            LIMIT 1
            """,
            (document_id, revision_id),
        ).fetchone()
        if authorization is None:
            raise ApprovalError("There is no active authorization to revoke.")
        connection.execute(
            """
            UPDATE document_authorizations
            SET status = 'revoked', revoked_at = ?, revoked_by_user_id = ?,
                revocation_reason = ?
            WHERE authorization_id = ?
            """,
            (now, revoked_by_user_id, reason.strip() or "Authorization revoked by an administrator.", authorization["authorization_id"]),
        )
        connection.execute(
            """
            UPDATE documents
            SET status = 'Awaiting Approval', approved_revision_id = NULL,
                approved_revision_json = NULL, approval_timestamp = NULL,
                approved_by_user_id = NULL, updated_at = ?
            WHERE document_id = ?
            """,
            (now, document_id),
        )
        connection.execute(
            """
            UPDATE document_revisions
            SET status = 'Awaiting Approval', approved_at = NULL, updated_at = ?
            WHERE revision_id = ?
            """,
            (now, revision_id),
        )
        _add_activity(
            connection,
            document_id,
            revision_id,
            "authorization_revoked",
            "Purchase order authorization was revoked.",
            details={
                "authorization_id": authorization["authorization_id"],
                "reason": reason.strip() or "Authorization revoked by an administrator.",
            },
            event_key=f"{document_id}:authorization-revoked:{authorization['authorization_id']}",
            occurred_at=now,
        )
        record_document_event(
            connection,
            document_id=document_id,
            organization_id=str(document["organization_id"]),
            user_id=revoked_by_user_id,
            event_type="authorization_revoked",
            details={"authorization_id": authorization["authorization_id"]},
            occurred_at=now,
        )
    return get_document(document_id, path, organization_id=organization_id) or {}


def request_document_correction(
    *,
    document_id: str,
    revision_id: str,
    reason: str,
    requested_by_user_id: str,
    organization_id: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    if not reason.strip():
        raise ValueError("A reason is required when requesting a correction.")
    path = _ensure_database(database_path)
    now = _utc_now()
    with _connection(path) as connection:
        query = "SELECT * FROM documents WHERE document_id = ?"
        parameters: tuple[Any, ...] = (document_id,)
        if organization_id is not None:
            query += " AND organization_id = ?"
            parameters += (organization_id,)
        document = connection.execute(query, parameters).fetchone()
        if document is None:
            raise DocumentNotFoundError("The purchase order was not found.")
        if document["current_revision_id"] != revision_id:
            raise StaleRevisionError("Only the current revision can be returned for correction.")
        if document["status"] not in {"Awaiting Approval", "Needs Review"} or not document[
            "reviewed_by_user_id"
        ]:
            raise ApprovalError("Only a reviewed purchase order can be returned for correction.")
        connection.execute(
            "UPDATE documents SET status = 'Correction Required', updated_at = ? WHERE document_id = ?",
            (now, document_id),
        )
        connection.execute(
            "UPDATE document_revisions SET status = 'Correction Required', updated_at = ? WHERE revision_id = ?",
            (now, revision_id),
        )
        _add_activity(
            connection,
            document_id,
            revision_id,
            "correction_requested",
            "The purchase order was returned for correction.",
            details={"reason": reason.strip()},
            event_key=f"{document_id}:correction-requested:{revision_id}:{uuid.uuid4()}",
            occurred_at=now,
        )
        record_document_event(
            connection,
            document_id=document_id,
            organization_id=str(document["organization_id"]),
            user_id=requested_by_user_id,
            event_type="correction_requested",
            details={"revision_id": revision_id, "reason": reason.strip()},
            occurred_at=now,
        )
    return get_document(document_id, path, organization_id=organization_id) or {}


def defer_document(
    *,
    document_id: str,
    revision_id: str,
    employee_name: str | None = None,
    database_path: str | Path | None = None,
) -> None:
    """Record a deferral without changing the document's Needs Review status."""
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        document = connection.execute(
            "SELECT status, current_revision_id FROM documents WHERE document_id = ?",
            (document_id,),
        ).fetchone()
        if document is None:
            raise DocumentNotFoundError(f"Document {document_id!r} was not found.")
        if document["current_revision_id"] != revision_id:
            raise StaleRevisionError("Only the current revision can be deferred.")
        if document["status"] not in {"Needs Review", "Awaiting Approval"}:
            raise ApprovalError("Only a purchase order needing review can be deferred.")
        _add_activity(
            connection,
            document_id,
            revision_id,
            "deferred",
            "Purchase order review was deferred.",
            details={"employee_name": employee_name or None},
            event_key=f"{document_id}:deferred:{revision_id}:{uuid.uuid4()}",
        )


def link_revised_purchase_order(
    *,
    document_id: str,
    parent_document_id: str,
    database_path: str | Path | None = None,
) -> None:
    """Explicitly link a business duplicate as a revised purchase order."""
    if document_id == parent_document_id:
        raise ValueError("A purchase order cannot be its own revision.")
    path = _ensure_database(database_path)
    now = _utc_now()
    with _connection(path) as connection:
        current = connection.execute(
            "SELECT parent_document_id FROM documents WHERE document_id = ?",
            (document_id,),
        ).fetchone()
        parent = connection.execute(
            "SELECT document_id FROM documents WHERE document_id = ?",
            (parent_document_id,),
        ).fetchone()
        if current is None or parent is None:
            raise DocumentNotFoundError("The purchase order to link was not found.")
        if current["parent_document_id"] not in (None, parent_document_id):
            raise DocumentStoreError("This purchase order is already linked to another revision.")
        connection.execute(
            "UPDATE documents SET parent_document_id = ?, updated_at = ? WHERE document_id = ?",
            (parent_document_id, now, document_id),
        )
        _add_activity(
            connection,
            document_id,
            None,
            "revised_purchase_order",
            "Purchase order was explicitly linked as a revised document.",
            details={"source_document_id": parent_document_id},
            event_key=f"{document_id}:parent:{parent_document_id}",
            occurred_at=now,
        )


def record_excel_generated(
    *,
    document_id: str,
    revision_id: str,
    byte_count: int,
    organization_id: str | None = None,
    exported_by_user_id: str | None = None,
    database_path: str | Path | None = None,
) -> None:
    """Atomically verify current approval and record workbook generation."""
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        document_query = (
            "SELECT status, organization_id, document_hash, current_revision_id, approved_revision_id, approved_revision_json "
            "FROM documents WHERE document_id = ?"
        )
        document_parameters: tuple[Any, ...] = (document_id,)
        if organization_id is not None:
            document_query += " AND organization_id = ?"
            document_parameters += (organization_id,)
        document = connection.execute(
            document_query,
            document_parameters,
        ).fetchone()
        revision = connection.execute(
            "SELECT revision_id, status, reviewed_data_json, validation_summary_json "
            "FROM document_revisions WHERE document_id = ? AND revision_id = ?",
            (document_id, revision_id),
        ).fetchone()
        if document is None or revision is None:
            raise DocumentNotFoundError("The approved purchase order was not found.")
        if (
            document["status"] != "Approved"
            or document["current_revision_id"] != revision_id
            or document["approved_revision_id"] != revision_id
            or revision["status"] != "Approved"
            or document["approved_revision_json"] != revision["reviewed_data_json"]
        ):
            raise ApprovalError(
                "Only the currently approved revision can be exported."
            )
        validation = _json_loads(revision["validation_summary_json"], {})
        if int(validation.get("error_count") or 0) > 0:
            raise ApprovalError("This revision has unresolved validation issues.")
        authorization = connection.execute(
            """
            SELECT status, revision_id, content_hash
            FROM document_authorizations
            WHERE document_id = ? AND organization_id = ?
            ORDER BY (status = 'authorized') DESC, authorized_at DESC, rowid DESC
            LIMIT 1
            """,
            (document_id, document["organization_id"]),
        ).fetchone()
        if (
            authorization is None
            or authorization["status"] != "authorized"
            or authorization["revision_id"] != revision_id
            or authorization["content_hash"]
            != _authorization_content_hash(document["document_hash"], revision)
        ):
            raise ApprovalError(
                "Authorize the current revision before creating an Excel workbook."
            )
        if exported_by_user_id:
            connection.execute(
                "UPDATE documents SET exported_by_user_id = ? WHERE document_id = ?",
                (exported_by_user_id, document_id),
            )
            record_document_event(
                connection,
                document_id=document_id,
                organization_id=str(document["organization_id"]),
                user_id=exported_by_user_id,
                event_type="exported",
                details={"revision_id": revision_id, "byte_count": int(byte_count)},
            )
        _add_activity(
            connection,
            document_id,
            revision_id,
            "excel_generated",
            "Excel workbook generated from the approved purchase order.",
            details={"byte_count": int(byte_count)},
            event_key=f"{document_id}:excel-generated:{revision_id}:{uuid.uuid4()}",
        )


def reject_document(
    *,
    document_id: str,
    revision_id: str,
    employee_name: str,
    reason: str,
    organization_id: str | None = None,
    reviewed_by_user_id: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    path = _ensure_database(database_path)
    if not reason.strip():
        raise ValueError("A reason is required when rejecting a purchase order.")
    now = _utc_now()
    with _connection(path) as connection:
        document_query = "SELECT * FROM documents WHERE document_id = ?"
        document_parameters: tuple[Any, ...] = (document_id,)
        if organization_id is not None:
            document_query += " AND organization_id = ?"
            document_parameters += (organization_id,)
        document = connection.execute(
            document_query, document_parameters
        ).fetchone()
        revision = connection.execute(
            "SELECT * FROM document_revisions WHERE revision_id = ? AND document_id = ?",
            (revision_id, document_id),
        ).fetchone()
        if document is None or revision is None:
            raise DocumentNotFoundError("The purchase order or revision was not found.")
        if document["current_revision_id"] != revision_id:
            raise StaleRevisionError("Only the current revision can be rejected.")
        if document["status"] not in {"Needs Review", "Awaiting Approval"}:
            raise ApprovalError("Only a purchase order needing review can be rejected.")
        connection.execute(
            """
            UPDATE documents SET status = 'Rejected', updated_at = ?,
                reviewed_by_user_id = COALESCE(?, reviewed_by_user_id)
            WHERE document_id = ? AND (? IS NULL OR organization_id = ?)
            """,
            (now, reviewed_by_user_id, document_id, organization_id, organization_id),
        )
        connection.execute(
            "UPDATE document_revisions SET status = 'Rejected', updated_at = ? WHERE revision_id = ?",
            (now, revision_id),
        )
        _add_activity(
            connection,
            document_id,
            revision_id,
            "rejected",
            "Purchase order rejected during human review.",
            details={"employee_name": employee_name, "reason": reason.strip()},
            event_key=f"{document_id}:rejected:{revision_id}",
            occurred_at=now,
        )
        if reviewed_by_user_id:
            record_document_event(
                connection,
                document_id=document_id,
                organization_id=str(document["organization_id"]),
                user_id=reviewed_by_user_id,
                event_type="rejected",
                details={"revision_id": revision_id, "reason": reason.strip()},
                occurred_at=now,
            )
    return get_document(document_id, path, organization_id=organization_id) or {}


def record_activity(
    document_id: str,
    event_type: str,
    summary: str,
    *,
    revision_id: str | None = None,
    details: Mapping[str, Any] | None = None,
    database_path: str | Path | None = None,
) -> None:
    path = _ensure_database(database_path)
    event_key = f"{document_id}:{event_type}:{uuid.uuid4()}"
    with _connection(path) as connection:
        _add_activity(
            connection,
            document_id,
            revision_id,
            event_type,
            summary,
            details=details,
            event_key=event_key,
        )


def record_document_processing_metadata(
    document_id: str,
    organization_id: str,
    user_id: str,
    details: Mapping[str, Any],
    database_path: str | Path | None = None,
) -> None:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        record_document_event(
            connection,
            document_id=document_id,
            organization_id=organization_id,
            user_id=user_id,
            event_type="ai_processing_metadata",
            details=details,
        )


def _decode_revision(row: sqlite3.Row | Mapping[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    result = dict(row)
    for column in _JSON_COLUMNS:
        if column in result:
            output_name = column.removesuffix("_json")
            result[output_name] = _json_loads(result[column], {})
    return result


def _decode_correction(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
    result = dict(row)
    result["original_value"] = _json_loads(result.pop("original_value_json"), None)
    result["corrected_value"] = _json_loads(result.pop("corrected_value_json"), None)
    return result


def _decode_activity(row: sqlite3.Row | Mapping[str, Any]) -> dict[str, Any]:
    result = dict(row)
    result["details"] = _json_loads(result.pop("details_json"), {})
    return result


def get_document(
    document_id: str,
    database_path: str | Path | None = None,
    *,
    organization_id: str | None = None,
) -> dict[str, Any] | None:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        query = "SELECT * FROM documents WHERE document_id = ?"
        parameters: tuple[Any, ...] = (document_id,)
        if organization_id is not None:
            query += " AND organization_id = ?"
            parameters += (organization_id,)
        row = connection.execute(query, parameters).fetchone()
        if row is None:
            return None
        document = dict(row)
        document["original_ai_extraction"] = _json_loads(
            document.get("original_ai_extraction_json"), {}
        )
        document["latest_reviewed_data"] = _json_loads(
            document.get("latest_reviewed_data_json"), {}
        )
        document["approved_revision"] = _json_loads(
            document.get("approved_revision_json"), {}
        )
        revision_row = connection.execute(
            "SELECT * FROM document_revisions WHERE revision_id = ?",
            (document.get("current_revision_id"),),
        ).fetchone()
        current_revision = _decode_revision(revision_row)
        approved_row = connection.execute(
            "SELECT * FROM document_revisions WHERE revision_id = ?",
            (document.get("approved_revision_id"),),
        ).fetchone()
        approved_revision = _decode_revision(approved_row)
        revision_rows = connection.execute(
            """
            SELECT revision_id, revision_number, status, created_at, updated_at, approved_at
            FROM document_revisions WHERE document_id = ?
            ORDER BY revision_number
            """,
            (document_id,),
        ).fetchall()
        if current_revision:
            item_rows = connection.execute(
                """
                SELECT item_index, item_number, product_description, quantity,
                       unit_of_measure, unit_price, line_amount
                FROM product_line_items WHERE revision_id = ? ORDER BY item_index
                """,
                (document["current_revision_id"],),
            ).fetchall()
            current_revision["line_items"] = [dict(item) for item in item_rows]
        correction_rows = connection.execute(
            """
            SELECT * FROM correction_history WHERE document_id = ?
            ORDER BY corrected_at, correction_id
            """,
            (document_id,),
        ).fetchall()
        activity_rows = connection.execute(
            """
            SELECT * FROM activity_history WHERE document_id = ?
            ORDER BY occurred_at, id
            """,
            (document_id,),
        ).fetchall()
        identity_row = connection.execute(
            """
            SELECT d.organization_id, o.company_name AS organization_name,
                   o.organization_code, o.logo_url AS organization_logo,
                   uploader.full_name AS uploaded_by_name,
                   uploader.email AS uploaded_by_email,
                   uploader.employee_id AS uploaded_by_employee_id,
                   COALESCE(uploader.access_role, uploader.role) AS uploaded_by_role,
                   processor.full_name AS processed_by_name,
                   reviewer.full_name AS reviewed_by_name,
                   reviewer.employee_id AS reviewed_by_employee_id,
                   COALESCE(reviewer.access_role, reviewer.role) AS reviewed_by_role,
                   approver.full_name AS approved_by_name,
                   approver.employee_id AS approved_by_employee_id,
                   COALESCE(approver.access_role, approver.role) AS approved_by_role
            FROM documents d
            LEFT JOIN organizations o ON o.organization_id = d.organization_id
            LEFT JOIN users uploader ON uploader.user_id = d.uploaded_by_user_id
            LEFT JOIN users processor ON processor.user_id = d.processed_by_user_id
            LEFT JOIN users reviewer ON reviewer.user_id = d.reviewed_by_user_id
            LEFT JOIN users approver ON approver.user_id = d.approved_by_user_id
            WHERE d.document_id = ?
            """,
            (document_id,),
        ).fetchone()
        submission_row = connection.execute(
            "SELECT * FROM document_submissions WHERE document_id = ?",
            (document_id,),
        ).fetchone()
        authorization_row = connection.execute(
            """
            SELECT * FROM document_authorizations
            WHERE document_id = ?
            ORDER BY (status = 'authorized') DESC, authorized_at DESC, rowid DESC
            LIMIT 1
            """,
            (document_id,),
        ).fetchone()
    document["current_revision"] = current_revision
    document["approved_revision_record"] = approved_revision
    document["revisions"] = [dict(item) for item in revision_rows]
    document["corrections"] = [_decode_correction(row) for row in correction_rows]
    document["activities"] = [_decode_activity(row) for row in activity_rows]
    if identity_row is not None:
        document.update(dict(identity_row))
    if submission_row is not None:
        submission = dict(submission_row)
        document["user_comment"] = submission["user_comment"]
        document["uploaded_at"] = submission["submitted_at"]
        document["uploaded_by_employee_id"] = submission["uploaded_by_employee_id"]
    else:
        document.setdefault("user_comment", "")
        document.setdefault("uploaded_at", document.get("created_at") or document.get("processed_at"))
    if authorization_row is None:
        document["authorization_status"] = "Pending Authorization"
    else:
        authorization = dict(authorization_row)
        document["authorization_status"] = (
            "Authorized" if authorization["status"] == "authorized" else "Revoked"
        )
        document["authorized_by_user_id"] = authorization["authorized_by_user_id"]
        document["authorized_by_name"] = authorization["authorized_by_name"]
        document["authorized_by_employee_id"] = authorization["authorized_by_employee_id"]
        document["authorization_method"] = authorization["authorization_method"]
        document["authorization_timestamp"] = authorization["authorized_at"]
        if (
            authorization["status"] == "authorized"
            and current_revision is not None
            and (
                authorization["revision_id"] != document.get("current_revision_id")
                or authorization["content_hash"]
                != _authorization_content_hash(document.get("document_hash"), {
                    "revision_id": current_revision["revision_id"],
                    "reviewed_data_json": _json_dumps(current_revision.get("reviewed_data") or {}),
                    "validation_summary_json": _json_dumps(current_revision.get("validation_summary") or {}),
                })
            )
        ):
            document["authorization_status"] = "Revoked"
    return document


def find_document_by_hash(
    document_hash: str,
    database_path: str | Path | None = None,
    *,
    organization_id: str | None = None,
) -> dict[str, Any] | None:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        query = "SELECT document_id FROM documents WHERE document_hash = ?"
        parameters: tuple[Any, ...] = (document_hash,)
        if organization_id is not None:
            query += " AND organization_id = ?"
            parameters += (organization_id,)
        row = connection.execute(query, parameters).fetchone()
    return (
        get_document(str(row["document_id"]), path, organization_id=organization_id)
        if row
        else None
    )


def find_business_duplicate(
    purchase_order_number: str,
    buyer_name: str,
    *,
    exclude_document_id: str | None = None,
    organization_id: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any] | None:
    po_normalized = _normalized_identity(purchase_order_number)
    buyer_normalized = _normalized_identity(buyer_name)
    if not po_normalized or not buyer_normalized:
        return None
    path = _ensure_database(database_path)
    query = """
        SELECT document_id FROM documents
        WHERE po_number_normalized = ? AND buyer_normalized = ?
    """
    params: list[Any] = [po_normalized, buyer_normalized]
    if organization_id is not None:
        query += " AND organization_id = ?"
        params.append(organization_id)
    if exclude_document_id:
        query += " AND document_id != ?"
        params.append(exclude_document_id)
    query += " ORDER BY processed_at DESC LIMIT 1"
    with _connection(path) as connection:
        row = connection.execute(query, params).fetchone()
    return (
        get_document(str(row["document_id"]), path, organization_id=organization_id)
        if row
        else None
    )


def list_documents(
    database_path: str | Path | None = None,
    *,
    organization_id: str | None = None,
) -> pd.DataFrame:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        rows = connection.execute(
            """
            SELECT document_id, document_name, document_hash, purchase_order_number, customer,
                   supplier_name, currency, processed_at, status, revision_number,
                   parent_document_id, approval_timestamp, pdf_reading_duration,
                   ai_extraction_duration, review_elapsed_duration,
                   total_workflow_duration, latest_reviewed_data_json
            FROM documents
            WHERE (? IS NULL OR organization_id = ?)
            ORDER BY processed_at DESC, id DESC
            """,
            (organization_id, organization_id),
        ).fetchall()
    records: list[dict[str, Any]] = []
    for row in rows:
        record = dict(row)
        reviewed = _json_loads(record.pop("latest_reviewed_data_json"), {})
        record["grand_total"] = reviewed.get("grand_total")
        records.append(record)
    columns = [
        "document_id",
        "document_name",
        "document_hash",
        "purchase_order_number",
        "customer",
        "supplier_name",
        "currency",
        "processed_at",
        "status",
        "revision_number",
        "parent_document_id",
        "approval_timestamp",
        "pdf_reading_duration",
        "ai_extraction_duration",
        "review_elapsed_duration",
        "total_workflow_duration",
        "grand_total",
    ]
    return pd.DataFrame(records, columns=columns)


def query_documents(
    *,
    search: str | None = None,
    status: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    sort_by: str = "processed_at",
    order: str = "desc",
    page: int = 1,
    page_size: int = 25,
    organization_id: str | None = None,
    user_id: str | None = None,
    user_ids: Sequence[str] | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    """Return one filtered document page without loading the complete history."""
    if isinstance(page, bool) or page < 1:
        raise ValueError("Page must be a positive integer.")
    if isinstance(page_size, bool) or not 1 <= page_size <= 100:
        raise ValueError("Page size must be between 1 and 100.")
    if status is not None and status not in DOCUMENT_STATUSES:
        raise ValueError("Choose a supported document status.")
    sortable_columns = {
        "processed_at": "d.processed_at",
        "purchase_order_number": "d.purchase_order_number",
        "customer": "d.customer",
        "supplier_name": "d.supplier_name",
        "status": "d.status",
    }
    if sort_by not in sortable_columns:
        raise ValueError("Choose a supported document sort field.")
    if order.casefold() not in {"asc", "desc"}:
        raise ValueError("Sort order must be 'asc' or 'desc'.")

    clauses: list[str] = []
    parameters: list[Any] = []
    if organization_id is not None:
        clauses.append("d.organization_id = ?")
        parameters.append(organization_id)
    if user_id is not None:
        clauses.append("d.uploaded_by_user_id = ?")
        parameters.append(user_id)
    if user_ids is not None:
        selected_ids = sorted(set(user_ids))
        if not selected_ids:
            clauses.append("0")
        else:
            clauses.append(
                f"d.uploaded_by_user_id IN ({', '.join('?' for _ in selected_ids)})"
            )
            parameters.extend(selected_ids)
    if search and search.strip():
        escaped = (
            search.strip()
            .replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        pattern = f"%{escaped}%"
        clauses.append(
            "("
            "d.purchase_order_number LIKE ? ESCAPE '\\' COLLATE NOCASE OR "
            "d.customer LIKE ? ESCAPE '\\' COLLATE NOCASE OR "
            "d.supplier_name LIKE ? ESCAPE '\\' COLLATE NOCASE OR "
            "d.document_name LIKE ? ESCAPE '\\' COLLATE NOCASE"
            ")"
        )
        parameters.extend((pattern, pattern, pattern, pattern))
    if status == "Awaiting Approval":
        clauses.append(
            "(d.status = 'Awaiting Approval' OR "
            "(d.status = 'Needs Review' AND d.reviewed_by_user_id IS NOT NULL))"
        )
    elif status == "Needs Review":
        clauses.append("d.status = 'Needs Review' AND d.reviewed_by_user_id IS NULL")
    elif status:
        clauses.append("d.status = ?")
        parameters.append(status)
    if date_from:
        clauses.append("substr(d.processed_at, 1, 10) >= ?")
        parameters.append(date_from)
    if date_to:
        clauses.append("substr(d.processed_at, 1, 10) <= ?")
        parameters.append(date_to)

    where_clause = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    sort_column = sortable_columns[sort_by]
    sort_direction = order.upper()
    offset = (page - 1) * page_size
    with _connection(database_path) as connection:
        total = int(
            connection.execute(
                f"SELECT COUNT(*) FROM documents d{where_clause}", parameters
            ).fetchone()[0]
        )
        rows = connection.execute(
            f"""
            SELECT d.document_id, d.organization_id, d.document_name, d.document_hash,
                   d.purchase_order_number, d.customer, d.supplier_name, d.currency,
                   d.processed_at, d.status, d.revision_number, d.parent_document_id,
                   d.approval_timestamp, d.pdf_reading_duration, d.ai_extraction_duration,
                   d.review_elapsed_duration, d.total_workflow_duration,
                   d.current_revision_id, d.reviewed_by_user_id,
                   d.latest_reviewed_data_json,
                   o.company_name AS organization_name, o.organization_code,
                   submission.submitted_at AS uploaded_at,
                   uploader.full_name AS uploaded_by_name,
                   submission.uploaded_by_employee_id,
                   auth.status AS authorization_record_status,
                   auth.revision_id AS authorization_revision_id,
                   auth.content_hash AS authorization_content_hash,
                   auth.authorized_by_name, auth.authorized_by_employee_id,
                   revision.reviewed_data_json AS current_reviewed_data_json,
                   revision.validation_summary_json AS current_validation_summary_json
            FROM documents d
            LEFT JOIN organizations o ON o.organization_id = d.organization_id
            LEFT JOIN users uploader ON uploader.user_id = d.uploaded_by_user_id
            LEFT JOIN document_submissions submission ON submission.document_id = d.document_id
            LEFT JOIN document_revisions revision ON revision.revision_id = d.current_revision_id
            LEFT JOIN document_authorizations auth ON auth.authorization_id = (
                SELECT latest.authorization_id
                FROM document_authorizations latest
                WHERE latest.document_id = d.document_id
                ORDER BY (latest.status = 'authorized') DESC,
                         latest.authorized_at DESC, latest.rowid DESC
                LIMIT 1
            )
            {where_clause}
            ORDER BY {sort_column} {sort_direction}, d.id DESC
            LIMIT ? OFFSET ?
            """,
            (*parameters, page_size, offset),
        ).fetchall()
    items: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        if item["status"] == "Needs Review" and item.get("reviewed_by_user_id"):
            item["status"] = "Awaiting Approval"
        item.pop("reviewed_by_user_id", None)
        reviewed = _json_loads(item.pop("latest_reviewed_data_json"), {})
        item["grand_total"] = reviewed.get("grand_total")
        latest_status = item.pop("authorization_record_status")
        authorization_revision_id = item.pop("authorization_revision_id")
        authorization_content_hash = item.pop("authorization_content_hash")
        current_reviewed_json = item.pop("current_reviewed_data_json")
        current_validation_json = item.pop("current_validation_summary_json")
        if latest_status is None:
            item["authorization_status"] = "Pending Authorization"
            item.pop("authorized_by_name", None)
            item.pop("authorized_by_employee_id", None)
        else:
            item["authorization_status"] = (
                "Authorized"
                if latest_status == "authorized"
                and authorization_revision_id == item["current_revision_id"]
                and authorization_content_hash
                == hashlib.sha256(
                    "\0".join(
                        (
                            str(item.get("document_hash") or ""),
                            str(authorization_revision_id),
                            str(current_reviewed_json or ""),
                            str(current_validation_json or ""),
                        )
                    ).encode("utf-8")
                ).hexdigest()
                else "Revoked"
            )
        item.pop("current_revision_id", None)
        items.append(item)
    return {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": (total + page_size - 1) // page_size,
    }


def get_document_activity(
    database_path: str | Path | None = None,
    *,
    organization_id: str | None = None,
    user_id: str | None = None,
) -> list[dict[str, Any]]:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        rows = connection.execute(
            """
            SELECT substr(processed_at, 1, 10) AS activity_date,
                   COUNT(*) AS documents_processed
            FROM documents
            WHERE (? IS NULL OR organization_id = ?)
              AND (? IS NULL OR uploaded_by_user_id = ?)
            GROUP BY substr(processed_at, 1, 10)
            ORDER BY activity_date
            """,
            (organization_id, organization_id, user_id, user_id),
        ).fetchall()
    return [dict(row) for row in rows]


def get_document_events(
    *,
    organization_id: str | None = None,
    user_id: str | None = None,
    owner_user_id: str | None = None,
    owner_user_ids: Sequence[str] | None = None,
    document_id: str | None = None,
    limit: int = 100,
    database_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    if not 1 <= limit <= 500:
        raise ValueError("Limit must be between 1 and 500.")
    clauses: list[str] = []
    parameters: list[Any] = []
    if organization_id is not None:
        clauses.append("e.organization_id = ?")
        parameters.append(organization_id)
    if user_id is not None:
        clauses.append("e.user_id = ?")
        parameters.append(user_id)
    if owner_user_id is not None:
        clauses.append("d.uploaded_by_user_id = ?")
        parameters.append(owner_user_id)
    if owner_user_ids is not None:
        selected_ids = sorted(set(owner_user_ids))
        if not selected_ids:
            clauses.append("0")
        else:
            clauses.append(
                f"d.uploaded_by_user_id IN ({', '.join('?' for _ in selected_ids)})"
            )
            parameters.extend(selected_ids)
    if document_id is not None:
        clauses.append("e.document_id = ?")
        parameters.append(document_id)
    parameters.append(limit)
    with _connection(database_path) as connection:
        rows = connection.execute(
            f"""
            SELECT e.event_id, e.document_id, d.document_name, e.organization_id,
                   e.user_id, u.full_name AS user_name, e.event_type,
                   e.occurred_at, e.details_json
            FROM document_events e
            JOIN documents d ON d.document_id = e.document_id
            LEFT JOIN users u ON u.user_id = e.user_id
            {f"WHERE {' AND '.join(clauses)}" if clauses else ""}
            ORDER BY e.occurred_at DESC LIMIT ?
            """,
            parameters,
        ).fetchall()
    result = []
    for row in rows:
        event = dict(row)
        event["details"] = _json_loads(event.pop("details_json"), {})
        result.append(event)
    return result


def get_metrics(
    database_path: str | Path | None = None,
    *,
    organization_id: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        row = connection.execute(
            """
            SELECT COUNT(*) AS documents_processed,
                   SUM(CASE WHEN status IN ('Needs Review', 'Awaiting Approval', 'Correction Required') THEN 1 ELSE 0 END) AS needs_review,
                   SUM(CASE WHEN status = 'Approved' THEN 1 ELSE 0 END) AS approved_documents,
                   SUM(CASE WHEN status = 'Rejected' THEN 1 ELSE 0 END) AS rejected_documents,
                   AVG(ai_extraction_duration) AS average_ai_extraction_duration,
                   SUM(ai_extraction_duration) AS total_ai_extraction_duration
            FROM documents
            WHERE (? IS NULL OR organization_id = ?)
              AND (? IS NULL OR uploaded_by_user_id = ?)
            """,
            (organization_id, organization_id, user_id, user_id),
        ).fetchone()
        correction_row = connection.execute(
            """
            SELECT COUNT(*) AS correction_count,
                   COUNT(DISTINCT document_id) AS documents_corrected
            FROM correction_history
            WHERE (? IS NULL OR document_id IN (
                SELECT document_id FROM documents
                WHERE (? IS NULL OR organization_id = ?)
                  AND (? IS NULL OR uploaded_by_user_id = ?)
            ))
            """,
            (organization_id, organization_id, organization_id, user_id, user_id),
        ).fetchone()
        durations = connection.execute(
            """
            SELECT pdf_reading_duration, ai_extraction_duration,
                   review_elapsed_duration, total_workflow_duration
            FROM documents
            WHERE status = 'Approved' AND (? IS NULL OR organization_id = ?)
              AND (? IS NULL OR uploaded_by_user_id = ?)
            """,
            (organization_id, organization_id, user_id, user_id),
        ).fetchall()
    result = dict(row)
    result.update(dict(correction_row))
    result["time_saved_seconds"] = None
    result["approved_durations"] = [dict(item) for item in durations]
    return result


def get_admin_document_metrics(
    *,
    organization_id: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    clauses = ["(? IS NULL OR organization_id = ?)"]
    parameters: list[Any] = [organization_id, organization_id]
    if date_from:
        clauses.append("substr(processed_at, 1, 10) >= ?")
        parameters.append(date_from)
    if date_to:
        clauses.append("substr(processed_at, 1, 10) <= ?")
        parameters.append(date_to)
    where_clause = " AND ".join(clauses)
    with _connection(database_path) as connection:
        row = connection.execute(
            f"""
            SELECT COUNT(*) AS documents_processed,
                   COALESCE(SUM(CASE WHEN status = 'Approved' THEN 1 ELSE 0 END), 0) AS approved_documents,
                   COALESCE(SUM(CASE WHEN status IN ('Needs Review', 'Awaiting Approval', 'Correction Required') THEN 1 ELSE 0 END), 0) AS pending_reviews,
                   COALESCE(SUM(CASE WHEN status = 'Rejected' THEN 1 ELSE 0 END), 0) AS rejected_documents,
                   AVG(ai_extraction_duration) AS average_ai_extraction_duration,
                   AVG(total_workflow_duration) AS average_workflow_duration,
                   MAX(processed_at) AS last_document_activity
            FROM documents
            WHERE {where_clause}
            """,
            parameters,
        ).fetchone()
        corrections = connection.execute(
            f"""
            SELECT COUNT(*) AS correction_count,
                   COUNT(DISTINCT c.document_id) AS documents_corrected
            FROM correction_history c
            JOIN documents d ON d.document_id = c.document_id
            WHERE (? IS NULL OR d.organization_id = ?)
              {"AND substr(c.corrected_at, 1, 10) >= ?" if date_from else ""}
              {"AND substr(c.corrected_at, 1, 10) <= ?" if date_to else ""}
            """,
            [
                organization_id,
                organization_id,
                *([date_from] if date_from else []),
                *([date_to] if date_to else []),
            ],
        ).fetchone()
    result = dict(row)
    result.update(dict(corrections))
    result["approval_completion_rate"] = (
        result["approved_documents"] / result["documents_processed"]
        if result["documents_processed"]
        else None
    )
    return result


def get_productivity_records(
    *,
    organization_id: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, list[dict[str, Any]]]:
    path = _ensure_database(database_path)
    with _connection(path) as connection:
        query = """
            SELECT d.document_id, d.organization_id, d.created_at, d.status,
                   d.approval_timestamp, d.reviewed_by_user_id,
                   d.current_revision_id, d.approved_revision_id,
                   d.document_hash, d.approved_revision_json,
                   r.revision_id, r.status AS revision_status,
                   r.reviewed_data_json, r.validation_summary_json
            FROM documents d
            LEFT JOIN document_revisions r
              ON r.document_id = d.document_id
             AND r.revision_id = d.current_revision_id
        """
        parameters: tuple[Any, ...] = ()
        if organization_id is not None:
            query += " WHERE d.organization_id = ?"
            parameters = (organization_id,)
        rows = connection.execute(query, parameters).fetchall()
        documents: list[dict[str, Any]] = []
        for row in rows:
            document = dict(row)
            authorization = connection.execute(
                """
                SELECT revision_id, content_hash, status
                FROM document_authorizations
                WHERE document_id = ? AND organization_id = ?
                ORDER BY (status = 'authorized') DESC, authorized_at DESC, rowid DESC
                LIMIT 1
                """,
                (document["document_id"], document["organization_id"]),
            ).fetchone()
            validation = _json_loads(document.get("validation_summary_json"), {})
            approved_revision_matches = (
                document.get("status") == "Approved"
                and document.get("current_revision_id") is not None
                and document.get("current_revision_id")
                == document.get("approved_revision_id")
                and document.get("revision_id")
                == document.get("approved_revision_id")
                and document.get("revision_status") == "Approved"
                and document.get("approved_revision_json")
                == document.get("reviewed_data_json")
                and int(validation.get("error_count") or 0) == 0
            )
            document["export_eligible"] = bool(
                approved_revision_matches
                and authorization is not None
                and authorization["status"] == "authorized"
                and authorization["revision_id"] == document["current_revision_id"]
                and authorization["content_hash"]
                == _authorization_content_hash(
                    document.get("document_hash"),
                    row,
                )
            )
            documents.append(
                {
                    key: document[key]
                    for key in (
                        "document_id",
                        "organization_id",
                        "created_at",
                        "status",
                        "approval_timestamp",
                        "reviewed_by_user_id",
                        "export_eligible",
                    )
                }
            )
        event_query = """
            SELECT document_id, organization_id, occurred_at
            FROM document_events WHERE event_type = 'approved'
        """
        event_parameters: tuple[Any, ...] = ()
        if organization_id is not None:
            event_query += " AND organization_id = ?"
            event_parameters = (organization_id,)
        events = [
            dict(event)
            for event in connection.execute(
                event_query,
                event_parameters,
            ).fetchall()
        ]
    return {"documents": documents, "approval_events": events}


def get_organization_document_comparison(
    *,
    date_from: str | None = None,
    date_to: str | None = None,
    database_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    document_filters: list[str] = []
    document_parameters: list[Any] = []
    if date_from:
        document_filters.append("substr(d.processed_at, 1, 10) >= ?")
        document_parameters.append(date_from)
    if date_to:
        document_filters.append("substr(d.processed_at, 1, 10) <= ?")
        document_parameters.append(date_to)
    document_join = " AND ".join(["d.organization_id = o.organization_id", *document_filters])
    with _connection(database_path) as connection:
        rows = connection.execute(
            f"""
            SELECT o.organization_id, o.company_name, o.status AS organization_status,
                   COUNT(d.document_id) AS documents_processed,
                   COALESCE(SUM(CASE WHEN d.status = 'Approved' THEN 1 ELSE 0 END), 0) AS approved_documents,
                   COALESCE(SUM(CASE WHEN d.status IN ('Needs Review', 'Awaiting Approval', 'Correction Required') THEN 1 ELSE 0 END), 0) AS pending_reviews,
                   COALESCE(SUM(CASE WHEN d.status = 'Rejected' THEN 1 ELSE 0 END), 0) AS rejected_documents
            FROM organizations o
            LEFT JOIN documents d ON {document_join}
            GROUP BY o.organization_id
            ORDER BY documents_processed DESC, o.company_name COLLATE NOCASE
            """,
            document_parameters,
        ).fetchall()
    return [dict(row) for row in rows]


def get_monthly_document_activity(
    *,
    organization_id: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    database_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    clauses = ["(? IS NULL OR organization_id = ?)"]
    parameters: list[Any] = [organization_id, organization_id]
    if date_from:
        clauses.append("substr(processed_at, 1, 10) >= ?")
        parameters.append(date_from)
    if date_to:
        clauses.append("substr(processed_at, 1, 10) <= ?")
        parameters.append(date_to)
    with _connection(database_path) as connection:
        rows = connection.execute(
            f"""
            SELECT substr(processed_at, 1, 7) AS activity_month,
                   COUNT(*) AS documents_processed
            FROM documents
            WHERE {" AND ".join(clauses)}
            GROUP BY substr(processed_at, 1, 7)
            ORDER BY activity_month
            """,
            parameters,
        ).fetchall()
    return [dict(row) for row in rows]


def get_correction_history(
    document_id: str,
    database_path: str | Path | None = None,
    *,
    organization_id: str | None = None,
) -> list[dict[str, Any]]:
    document = get_document(
        document_id, database_path, organization_id=organization_id
    )
    if document is None:
        raise DocumentNotFoundError(f"Document {document_id!r} was not found.")
    return document["corrections"]


def get_activity_history(
    document_id: str,
    database_path: str | Path | None = None,
    *,
    organization_id: str | None = None,
) -> list[dict[str, Any]]:
    document = get_document(
        document_id, database_path, organization_id=organization_id
    )
    if document is None:
        raise DocumentNotFoundError(f"Document {document_id!r} was not found.")
    return document["activities"]


def backup_database(
    destination: str | Path,
    database_path: str | Path | None = None,
) -> Path:
    """Create a consistent SQLite backup without modifying the live database."""
    source_path = _ensure_database(database_path)
    destination_path = Path(destination).expanduser()
    if destination_path.resolve() == source_path.resolve():
        raise ValueError("Backup destination must differ from the live database.")
    destination_path.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(source_path)
    target = sqlite3.connect(destination_path)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    return destination_path


def restore_database(
    backup_path: str | Path,
    database_path: str | Path | None = None,
) -> Path:
    """Restore a consistent database snapshot, retaining a pre-restore copy."""
    source_path = Path(backup_path).expanduser()
    target_path = get_database_path(database_path)
    if not source_path.is_file():
        raise FileNotFoundError(f"Database backup not found: {source_path}")
    if source_path.resolve() == target_path.resolve():
        raise ValueError("Restore source and destination must be different files.")

    target_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = target_path.with_name(
        f"{target_path.name}.restore-{uuid.uuid4().hex}.tmp"
    )
    try:
        source = sqlite3.connect(source_path)
        temporary = sqlite3.connect(temporary_path)
        try:
            integrity = source.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0] != "ok":
                raise DocumentStoreError("The selected backup failed its integrity check.")
            tables = {
                row[0]
                for row in source.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).fetchall()
            }
            if "documents" not in tables:
                raise DocumentStoreError("The selected file is not a DocuFlow database.")
            source.backup(temporary)
            temporary.commit()
            restored_integrity = temporary.execute("PRAGMA integrity_check").fetchone()
            if not restored_integrity or restored_integrity[0] != "ok":
                raise DocumentStoreError("The restored database failed its integrity check.")
        finally:
            temporary.close()
            source.close()

        if target_path.exists():
            pre_restore_path = target_path.with_name(
                f"{target_path.stem}.pre-restore-{uuid.uuid4().hex[:8]}.bak"
            )
            backup_database(pre_restore_path, target_path)
        os.replace(temporary_path, target_path)
        initialize_database(target_path)
        return target_path
    finally:
        if temporary_path.exists():
            temporary_path.unlink()


__all__ = [
    "ApprovalError",
    "DEFAULT_DATABASE_PATH",
    "DOCUMENT_COLUMNS",
    "DOCUMENT_STATUSES",
    "DocumentNotFoundError",
    "DuplicateDocumentError",
    "StaleRevisionError",
    "approve_document",
    "backup_database",
    "create_document_record",
    "defer_document",
    "find_business_duplicate",
    "find_document_by_hash",
    "get_activity_history",
    "get_correction_history",
    "get_document_activity",
    "get_database_path",
    "get_document",
    "get_metrics",
    "get_productivity_records",
    "initialize_database",
    "list_documents",
    "link_revised_purchase_order",
    "record_activity",
    "record_excel_generated",
    "reject_document",
    "request_document_correction",
    "restore_database",
    "query_documents",
    "save_document_review",
]
