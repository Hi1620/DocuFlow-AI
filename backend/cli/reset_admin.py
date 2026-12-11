from __future__ import annotations

from datetime import datetime, timezone
from getpass import getpass
from pathlib import Path
import sqlite3
import uuid

from backend.security import (
    _normalized_email,
    hash_password,
    is_platform_admin_account,
    list_users,
)
from modules.database import backup_database, get_database_path


def _backup_path(database_path: Path) -> Path:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    suffix = uuid.uuid4().hex[:8]
    return database_path.with_name(
        f"{database_path.stem}.pre-admin-reset-{timestamp}-{suffix}"
        f"{database_path.suffix}.bak"
    )


def _update_platform_admin(
    *,
    user_id: str,
    full_name: str,
    email: str,
    password_hash: str,
    database_path: Path,
) -> None:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    connection = sqlite3.connect(database_path, timeout=15)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        with connection:
            connection.execute("BEGIN IMMEDIATE")
            account = connection.execute(
                """
                SELECT user_id FROM users
                WHERE user_id = ? AND role = 'admin'
                  AND CASE
                        WHEN COALESCE(access_role, '') = '' THEN role
                        ELSE access_role
                      END IN ('admin', 'super_admin')
                """,
                (user_id,),
            ).fetchone()
            if account is None:
                raise ValueError(
                    "The selected platform administrator changed; no reset was made."
                )

            email_owner = connection.execute(
                "SELECT user_id FROM users WHERE email = ? COLLATE NOCASE AND user_id != ?",
                (email, user_id),
            ).fetchone()
            if email_owner is not None:
                raise ValueError("That email address is already assigned to another account.")

            updated = connection.execute(
                """
                UPDATE users
                SET full_name = ?, email = ?, password_hash = ?,
                    must_change_password = 0, updated_at = ?
                WHERE user_id = ? AND role = 'admin'
                  AND CASE
                        WHEN COALESCE(access_role, '') = '' THEN role
                        ELSE access_role
                      END IN ('admin', 'super_admin')
                """,
                (full_name, email, password_hash, now, user_id),
            )
            if updated.rowcount != 1:
                raise ValueError("The platform administrator could not be updated.")

            connection.execute(
                """
                UPDATE sessions SET revoked_at = ?
                WHERE user_id = ? AND revoked_at IS NULL
                """,
                (now, user_id),
            )
            connection.execute(
                """
                INSERT INTO audit_logs
                    (audit_id, user_id, organization_id, action, resource_type,
                     resource_id, occurred_at, result)
                VALUES (?, ?, NULL, 'reset_platform_admin_credentials',
                        'user', ?, ?, 'success')
                """,
                (
                    str(uuid.uuid4()),
                    user_id,
                    user_id,
                    now,
                ),
            )
    finally:
        connection.close()


def main() -> int:
    database_path = get_database_path()
    if not database_path.is_file():
        print(f"No DocuFlow database found at {database_path}; nothing was changed.")
        return 1

    try:
        platform_admins = [
            user for user in list_users() if is_platform_admin_account(user)
        ]
    except sqlite3.Error as exc:
        print(f"Could not read the DocuFlow database: {exc}")
        return 1

    if not platform_admins:
        print("No platform administrator account was found; nothing was changed.")
        return 1

    if len(platform_admins) == 1:
        account = platform_admins[0]
    else:
        print("Platform administrator accounts:")
        for index, user in enumerate(platform_admins, start=1):
            print(f"{index}. {user['full_name']} <{user['email']}>")
        selection = input("Select the account number to reset: ").strip()
        try:
            selection_index = int(selection) - 1
            if not 0 <= selection_index < len(platform_admins):
                raise ValueError
            account = platform_admins[selection_index]
        except ValueError:
            print("Invalid selection; nothing was changed.")
            return 1

    print(f"Current platform administrator: {account['full_name']} <{account['email']}>")
    if input("Type RESET to continue: ").strip() != "RESET":
        print("Reset cancelled; nothing was changed.")
        return 0

    full_name = input("New name: ").strip()
    email = input("New email: ").strip()
    password = getpass("New password (12–128 characters, upper/lowercase and number): ")
    confirmation = getpass("Confirm new password: ")

    if not full_name:
        print("A name is required; nothing was changed.")
        return 1
    if password != confirmation:
        print("The passwords did not match; nothing was changed.")
        return 1

    backup_path: Path | None = None
    backup_created = False
    try:
        normalized_email, _ = _normalized_email(email)
        password_hash = hash_password(password)
        backup_path = _backup_path(database_path)
        backup_database(backup_path, database_path)
        backup_created = True
        _update_platform_admin(
            user_id=str(account["user_id"]),
            full_name=full_name,
            email=normalized_email,
            password_hash=password_hash,
            database_path=database_path,
        )
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(f"Reset failed; no credential changes were committed: {exc}")
        if backup_created and backup_path is not None:
            print(f"Pre-reset database backup: {backup_path}")
        return 1

    print(f"Platform administrator credentials updated for {normalized_email}.")
    print(f"Pre-reset database backup: {backup_path}")
    print("All existing sessions for this account have been revoked.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
