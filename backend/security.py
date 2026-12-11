from __future__ import annotations

from datetime import datetime, timedelta, timezone
from contextlib import contextmanager
import base64
from io import BytesIO
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Generator

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, Response, Security
from fastapi.security import APIKeyCookie
from PIL import Image, UnidentifiedImageError

from modules.database import LEGACY_ORGANIZATION_ID, get_database_path, initialize_database


SESSION_COOKIE = "docuflow_session"
CSRF_COOKIE = "docuflow_csrf"
SESSION_HOURS = 8
LOGIN_WINDOW_MINUTES = 15
LOGIN_ATTEMPT_LIMIT = 5
_HASHER = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, type=Type.ID)
_PASSWORD_POLICY = re.compile(r"^(?=.*[a-z])(?=.*[A-Z])(?=.*\d).{12,128}$")
_PERSONAL_EMAIL_DOMAINS = {
    "aol.com",
    "gmail.com",
    "googlemail.com",
    "gmx.com",
    "hotmail.com",
    "icloud.com",
    "live.com",
    "mac.com",
    "mail.com",
    "me.com",
    "msn.com",
    "outlook.com",
    "proton.me",
    "protonmail.com",
    "yahoo.com",
    "yahoo.co.uk",
    "yandex.com",
    "zoho.com",
}
_SESSION_COOKIE_AUTH = APIKeyCookie(
    name=SESSION_COOKIE,
    scheme_name="DocuFlowSession",
    description="HttpOnly session cookie issued by /api/v1/auth/login.",
    auto_error=False,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _timestamp(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _account_payload(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    result = dict(row)
    if result.get("access_role"):
        result["role"] = result["access_role"]
    result.setdefault("employee_id", None)
    result.setdefault("department", "")
    result.setdefault("designation", "")
    result.setdefault("manager_user_id", None)
    result.setdefault("profile_image", None)
    if "must_change_password" in result:
        result["must_change_password"] = bool(result["must_change_password"])
    return result


def is_platform_admin_account(user: dict[str, Any]) -> bool:
    return user.get("role") in {"admin", "super_admin"}


def _normalized_domain(value: str) -> str:
    domain = value.strip().casefold().rstrip(".")
    if domain.startswith("@"):
        domain = domain[1:]
    if not domain or "*" in domain or "/" in domain or "@" in domain:
        raise ValueError("Enter an exact corporate email domain, such as example.test.")
    try:
        domain = domain.encode("idna").decode("ascii")
    except UnicodeError as exc:
        raise ValueError("Enter a valid corporate email domain.") from exc
    labels = domain.split(".")
    if any(
        not label
        or len(label) > 63
        or label.startswith("-")
        or label.endswith("-")
        or not re.fullmatch(r"[a-z0-9-]+", label)
        for label in labels
    ):
        raise ValueError("Enter a valid corporate email domain.")
    return domain


def _normalized_email(email: str) -> tuple[str, str]:
    value = email.strip().casefold()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
        raise ValueError("Enter a valid corporate email address.")
    local, domain = value.rsplit("@", 1)
    return f"{local}@{_normalized_domain(domain)}", _normalized_domain(domain)


def _corporate_domain(value: str) -> str:
    domain = _normalized_domain(value)
    if domain in _PERSONAL_EMAIL_DOMAINS:
        raise ValueError("Personal email providers cannot be organization domains.")
    return domain


def _validate_organization_email(
    connection: sqlite3.Connection,
    organization_id: str,
    email: str,
) -> str:
    normalized_email, domain = _normalized_email(email)
    if domain in _PERSONAL_EMAIL_DOMAINS:
        raise ValueError("Personal email addresses are not allowed for organization accounts.")
    allowed = connection.execute(
        "SELECT 1 FROM organization_domains WHERE organization_id = ? AND domain = ? COLLATE NOCASE",
        (organization_id, domain),
    ).fetchone()
    if allowed is None:
        raise ValueError("The email domain is not authorized for this organization.")
    return normalized_email


def _effective_role(row: sqlite3.Row | dict[str, Any]) -> str:
    return str(row["access_role"] or row["role"])


def _organization_domains(
    connection: sqlite3.Connection,
    organization_id: str,
) -> list[str]:
    return [
        str(row["domain"])
        for row in connection.execute(
            "SELECT domain FROM organization_domains WHERE organization_id = ? ORDER BY domain",
            (organization_id,),
        ).fetchall()
    ]


@contextmanager
def _connect(
    database_path: str | Path | None = None,
) -> Generator[sqlite3.Connection, None, None]:
    path = get_database_path(database_path)
    if not path.is_file():
        initialize_database(path)
    connection = sqlite3.connect(path, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 15000")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def hash_password(password: str) -> str:
    if not _PASSWORD_POLICY.fullmatch(password):
        raise ValueError(
            "Passwords must be 12–128 characters and include uppercase, lowercase, and a number."
        )
    return _HASHER.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _HASHER.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def verify_user_password(user_id: str, password: str) -> bool:
    with _connect() as connection:
        user = connection.execute(
            "SELECT password_hash, status FROM users WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    return bool(
        user
        and user["status"] == "active"
        and verify_password(str(user["password_hash"]), password)
    )


def decode_image_data(image_data: str) -> tuple[bytes, str]:
    if len(image_data) > 700_000:
        raise ValueError("Image files must not exceed 512 KB.")
    if "," not in image_data:
        raise ValueError("Upload a PNG or JPG image.")
    prefix, encoded = image_data.split(",", 1)
    if prefix == "data:image/png;base64":
        image_format, mime_type = "PNG", "image/png"
    elif prefix in {"data:image/jpeg;base64", "data:image/jpg;base64"}:
        image_format, mime_type = "JPEG", "image/jpeg"
    else:
        raise ValueError("Only PNG and JPG images are supported.")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, base64.binascii.Error) as exc:
        raise ValueError("The uploaded image data is invalid.") from exc
    if not raw or len(raw) > 512 * 1024:
        raise ValueError("Image files must be between 1 byte and 512 KB.")
    try:
        with Image.open(BytesIO(raw)) as image:
            if image.format != image_format:
                raise ValueError("The image content does not match its file type.")
            if image.width > 4096 or image.height > 4096 or image.width * image.height > 16_000_000:
                raise ValueError("Image dimensions must not exceed 4096 by 4096 pixels.")
            image.verify()
        with Image.open(BytesIO(raw)) as image:
            image.load()
            normalized = BytesIO()
            if image_format == "JPEG":
                image.convert("RGB").save(normalized, format="JPEG", quality=92, optimize=True)
            else:
                image.save(normalized, format="PNG", optimize=True)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("The uploaded image is invalid or could not be decoded.") from exc
    return normalized.getvalue(), mime_type


def cookie_secure(request: Request | None = None) -> bool:
    configured = os.getenv("DOCUFLOW_COOKIE_SECURE")
    if configured is not None:
        return configured.casefold() in {"1", "true", "yes"}
    return (
        (request is not None and request.url.scheme == "https")
        or os.getenv("DOCUFLOW_ENV", "development").casefold() == "production"
    )


def set_session_cookies(
    response: Response,
    token: str,
    csrf_token: str,
    request: Request,
) -> None:
    common = {
        "secure": cookie_secure(request),
        "samesite": "strict",
        "path": "/",
        "max_age": SESSION_HOURS * 60 * 60,
    }
    response.set_cookie(
        SESSION_COOKIE,
        token,
        httponly=True,
        **common,
    )
    response.set_cookie(
        CSRF_COOKIE,
        csrf_token,
        httponly=False,
        **common,
    )


def clear_session_cookies(response: Response, request: Request) -> None:
    for name in (SESSION_COOKIE, CSRF_COOKIE):
        response.delete_cookie(
            name,
            path="/",
            secure=cookie_secure(request),
            httponly=name == SESSION_COOKIE,
            samesite="strict",
        )


def issue_csrf_cookie(response: Response, request: Request) -> str:
    token = secrets.token_urlsafe(32)
    response.set_cookie(
        CSRF_COOKIE,
        token,
        httponly=False,
        secure=cookie_secure(request),
        samesite="strict",
        path="/",
        max_age=SESSION_HOURS * 60 * 60,
    )
    return token


def _validate_csrf(request: Request, expected_hash: str | None = None) -> str:
    cookie = request.cookies.get(CSRF_COOKIE, "")
    header = request.headers.get("X-CSRF-Token", "")
    if not cookie or not header or not hmac.compare_digest(cookie, header):
        raise HTTPException(
            status_code=403,
            detail={"code": "csrf_failed", "message": "Refresh the page and try again."},
        )
    if expected_hash is not None and not hmac.compare_digest(_hash(cookie), expected_hash):
        raise HTTPException(
            status_code=403,
            detail={"code": "csrf_failed", "message": "Refresh the page and try again."},
        )
    return cookie


def validate_login_csrf(request: Request) -> str:
    return _validate_csrf(request)


def enforce_login_rate_limit(email: str, client_host: str) -> None:
    now = _timestamp(_now())
    cutoff = _timestamp(_now() - timedelta(minutes=LOGIN_WINDOW_MINUTES))
    email_key = _hash(email.strip().casefold())
    ip_key = _hash(client_host or "unknown")
    with _connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("DELETE FROM login_attempts WHERE attempted_at < ?", (cutoff,))
        count = connection.execute(
            """
            SELECT COUNT(*) FROM login_attempts
            WHERE attempted_at >= ? AND (email_key = ? OR ip_key = ?)
            """,
            (cutoff, email_key, ip_key),
        ).fetchone()[0]
        if int(count) >= LOGIN_ATTEMPT_LIMIT:
            raise HTTPException(
                status_code=429,
                detail={
                    "code": "login_rate_limited",
                    "message": "Too many sign-in attempts. Try again in 15 minutes.",
                },
            )
        connection.execute(
            "INSERT INTO login_attempts (email_key, ip_key, attempted_at) VALUES (?, ?, ?)",
            (email_key, ip_key, now),
        )


def authenticate(email: str, password: str, client_host: str) -> dict[str, Any]:
    enforce_login_rate_limit(email, client_host)
    with _connect() as connection:
        user = connection.execute(
            "SELECT * FROM users WHERE email = ? COLLATE NOCASE",
            (email.strip(),),
        ).fetchone()
        valid = bool(user and verify_password(str(user["password_hash"]), password))
        if not user:
            # Keep unknown-account and incorrect-password response timings comparable.
            _HASHER.hash(secrets.token_urlsafe(12))
        if not valid or user is None or user["status"] != "active":
            raise HTTPException(
                status_code=401,
                detail={
                    "code": "invalid_credentials",
                    "message": "Email or password is incorrect.",
                },
            )
        effective_role = _effective_role(user)
        if effective_role in {"client", "officer", "manager", "organization_admin"}:
            organization = connection.execute(
                "SELECT status FROM organizations WHERE organization_id = ?",
                (user["organization_id"],),
            ).fetchone()
            if organization is None or organization["status"] != "active":
                raise HTTPException(
                    status_code=401,
                    detail={
                        "code": "invalid_credentials",
                        "message": "Email or password is incorrect.",
                    },
                )
            try:
                _validate_organization_email(
                    connection,
                    str(user["organization_id"]),
                    str(user["email"]),
                )
            except ValueError as exc:
                raise HTTPException(
                    status_code=401,
                    detail={
                        "code": "invalid_credentials",
                        "message": "Email or password is incorrect.",
                    },
                ) from exc
        connection.execute(
            "DELETE FROM login_attempts WHERE email_key = ? OR ip_key = ?",
            (
                _hash(email.strip().casefold()),
                _hash(client_host or "unknown"),
            ),
        )
        now = _timestamp(_now())
        connection.execute(
            "UPDATE users SET last_login = ?, updated_at = ? WHERE user_id = ?",
            (now, now, user["user_id"]),
        )
        result = dict(user)
        result["role"] = effective_role
        result["last_login"] = now
        return result


def create_session(user_id: str) -> tuple[str, str, dict[str, Any]]:
    token = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(32)
    now = _now()
    session_id = str(uuid.uuid4())
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO sessions
                (session_id, token_hash, csrf_hash, user_id, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                _hash(token),
                _hash(csrf_token),
                user_id,
                _timestamp(now + timedelta(hours=SESSION_HOURS)),
                _timestamp(now),
            ),
        )
        user = connection.execute(
            """
            SELECT u.user_id, u.full_name, u.email, u.role, u.organization_id,
                   u.access_role, u.employee_id, u.department, u.designation,
                   u.manager_user_id, u.profile_image,
                   u.status, u.must_change_password, u.created_at, u.last_login,
                   o.company_name AS organization_name, o.organization_code,
                   o.logo_url AS organization_logo
            FROM users u LEFT JOIN organizations o USING (organization_id)
            WHERE u.user_id = ?
            """,
            (user_id,),
        ).fetchone()
        if user is None:
            raise RuntimeError("The authenticated account disappeared while creating its session.")
        domains = (
            _organization_domains(connection, str(user["organization_id"]))
            if user["organization_id"]
            else []
        )
        account = _account_payload(user)
        account["email_domains"] = domains
        return token, csrf_token, account


def current_user(
    request: Request,
    session_token: str | None = Security(_SESSION_COOKIE_AUTH),
) -> dict[str, Any]:
    token = session_token or request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(
            status_code=401,
            detail={"code": "authentication_required", "message": "Sign in to continue."},
        )
    with _connect() as connection:
        row = connection.execute(
            """
            SELECT s.session_id, s.csrf_hash, s.expires_at, s.revoked_at,
                   u.user_id, u.full_name, u.email, u.role, u.organization_id,
                   u.access_role, u.employee_id, u.department, u.designation,
                   u.manager_user_id, u.profile_image, u.status,
                   u.must_change_password, u.last_login,
                   o.company_name AS organization_name,
                   o.organization_code, o.logo_url AS organization_logo,
                   o.status AS organization_status
            FROM sessions s
            JOIN users u ON u.user_id = s.user_id
            LEFT JOIN organizations o ON o.organization_id = u.organization_id
            WHERE s.token_hash = ?
            """,
            (_hash(token),),
        ).fetchone()
        if (
            row is None
            or row["revoked_at"] is not None
            or str(row["expires_at"]) <= _timestamp(_now())
            or row["status"] != "active"
            or (
                _effective_role(row) in {"client", "officer", "manager", "organization_admin"}
                and row["organization_status"] != "active"
            )
        ):
            raise HTTPException(
                status_code=401,
                detail={"code": "session_expired", "message": "Your session has expired. Sign in again."},
            )
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            _validate_csrf(request, str(row["csrf_hash"]))
        user = {
            key: row[key]
            for key in (
                "user_id",
                "full_name",
                "email",
                "role",
                "organization_id",
                "organization_name",
                "organization_code",
                "employee_id",
                "department",
                "designation",
                "manager_user_id",
                "profile_image",
                "organization_logo",
                "last_login",
            )
        } | {
            "must_change_password": bool(row["must_change_password"]),
            "session_id": row["session_id"],
        }
        user["role"] = _effective_role(row)
        user["email_domains"] = _organization_domains(
            connection,
            str(row["organization_id"]),
        ) if row["organization_id"] else []
        if row["must_change_password"] and request.url.path not in {
            "/api/v1/auth/me",
            "/api/v1/auth/logout",
            "/api/v1/auth/change-password",
        }:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "password_change_required",
                    "message": "Change your temporary password before continuing.",
                },
            )
        request.state.user = user
        return user


def get_current_user(user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    return user


def require_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] not in {"admin", "super_admin"}:
        raise HTTPException(
            status_code=403,
            detail={"code": "admin_required", "message": "Administrator access is required."},
        )
    return user


def require_super_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] not in {"admin", "super_admin"}:
        raise HTTPException(
            status_code=403,
            detail={"code": "super_admin_required", "message": "Super Admin access is required."},
        )
    return user


def require_organization_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] != "organization_admin" or not user.get("organization_id"):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "organization_admin_required",
                "message": "Organization Admin access is required.",
            },
        )
    return user


def audit(
    user: dict[str, Any] | None,
    action: str,
    resource_type: str,
    resource_id: str | None,
    result: str = "success",
    organization_id: str | None = None,
) -> None:
    with _connect() as connection:
        connection.execute(
            """
            INSERT INTO audit_logs
                (audit_id, user_id, organization_id, action, resource_type,
                 resource_id, occurred_at, result)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(uuid.uuid4()),
                user.get("user_id") if user else None,
                organization_id
                if organization_id is not None
                else (user.get("organization_id") if user else None),
                action,
                resource_type,
                resource_id,
                _timestamp(_now()),
                result,
            ),
        )


def revoke_session(session_id: str) -> None:
    with _connect() as connection:
        connection.execute(
            "UPDATE sessions SET revoked_at = ? WHERE session_id = ? AND revoked_at IS NULL",
            (_timestamp(_now()), session_id),
        )


def create_organization(
    company_name: str,
    contact_email: str,
    *,
    organization_code: str | None = None,
    email_domains: list[str] | None = None,
    logo_url: str | None = None,
) -> dict[str, Any]:
    domains = sorted({_corporate_domain(domain) for domain in (email_domains or [])})
    if not domains:
        raise ValueError("Configure at least one authorized corporate email domain.")
    code = (organization_code or "").strip().upper()
    if not code or not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{1,15}", code):
        raise ValueError("Enter a unique organization code of 2–16 letters or numbers.")
    now = _timestamp(_now())
    organization_id = str(uuid.uuid4())
    with _connect() as connection:
        for domain in domains:
            if connection.execute(
                "SELECT 1 FROM organization_domains WHERE domain = ? COLLATE NOCASE",
                (domain,),
            ).fetchone():
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "domain_already_assigned",
                        "message": f"The domain {domain} is already assigned to an organization.",
                    },
                )
        if connection.execute(
            "SELECT 1 FROM organizations WHERE organization_code = ? COLLATE NOCASE",
            (code,),
        ).fetchone():
            raise HTTPException(
                status_code=409,
                detail={"code": "organization_code_exists", "message": "That organization code is already in use."},
            )
        connection.execute(
            """
            INSERT INTO organizations
                (organization_id, company_name, contact_email, organization_code,
                 logo_url, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'active', ?, ?)
            """,
            (
                organization_id,
                company_name.strip(),
                contact_email.strip(),
                code,
                logo_url,
                now,
                now,
            ),
        )
        connection.executemany(
            "INSERT INTO organization_domains(domain, organization_id, created_at) VALUES (?, ?, ?)",
            [(domain, organization_id, now) for domain in domains],
        )
        row = connection.execute(
            """
            SELECT o.*, (
                SELECT group_concat(domain, ',')
                FROM organization_domains WHERE organization_id = o.organization_id
            ) AS email_domains
            FROM organizations o WHERE organization_id = ?
            """,
            (organization_id,),
        ).fetchone()
        result = dict(row)
        result["email_domains"] = domains
        return result


def update_organization(
    organization_id: str,
    company_name: str,
    contact_email: str,
) -> dict[str, Any]:
    if organization_id == "legacy-org":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "legacy_organization_protected",
                "message": "Legacy organization details cannot be changed.",
            },
        )
    now = _timestamp(_now())
    with _connect() as connection:
        cursor = connection.execute(
            """
            UPDATE organizations
            SET company_name = ?, contact_email = ?, updated_at = ?
            WHERE organization_id = ?
            """,
            (company_name.strip(), contact_email.strip(), now, organization_id),
        )
        if cursor.rowcount != 1:
            raise HTTPException(status_code=404, detail="Organization not found.")
        row = connection.execute(
            """
            SELECT o.*,
                   (SELECT group_concat(domain, ',') FROM organization_domains d
                    WHERE d.organization_id = o.organization_id) AS domain_list,
                   (SELECT COUNT(*) FROM users u
                    WHERE u.organization_id = o.organization_id) AS user_count,
                   (SELECT COUNT(*) FROM documents d
                    WHERE d.organization_id = o.organization_id) AS document_count
            FROM organizations o WHERE o.organization_id = ?
            """,
            (organization_id,),
        ).fetchone()
        if row is None:
            raise RuntimeError("The organization could not be loaded after updating.")
        return dict(row)


def update_organization_domains(
    organization_id: str,
    email_domains: list[str],
) -> list[str]:
    domains = sorted({_corporate_domain(domain) for domain in email_domains})
    if not domains:
        raise ValueError("An organization must have at least one authorized email domain.")
    if organization_id == LEGACY_ORGANIZATION_ID:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "legacy_organization_protected",
                "message": "Domains for the protected legacy organization cannot be changed.",
            },
        )
    now = _timestamp(_now())
    with _connect() as connection:
        if connection.execute(
            "SELECT 1 FROM organizations WHERE organization_id = ?",
            (organization_id,),
        ).fetchone() is None:
            raise HTTPException(status_code=404, detail="Organization not found.")
        for domain in domains:
            assigned = connection.execute(
                "SELECT organization_id FROM organization_domains WHERE domain = ? COLLATE NOCASE",
                (domain,),
            ).fetchone()
            if assigned and assigned["organization_id"] != organization_id:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "domain_already_assigned",
                        "message": f"The domain {domain} is already assigned to another organization.",
                    },
                )
        connection.execute(
            "DELETE FROM organization_domains WHERE organization_id = ?",
            (organization_id,),
        )
        connection.executemany(
            "INSERT INTO organization_domains(domain, organization_id, created_at) VALUES (?, ?, ?)",
            [(domain, organization_id, now) for domain in domains],
        )
        connection.execute(
            "UPDATE sessions SET revoked_at = ? WHERE user_id IN "
            "(SELECT user_id FROM users WHERE organization_id = ?) AND revoked_at IS NULL",
            (now, organization_id),
        )
    return domains


def create_user(
    *,
    full_name: str,
    email: str,
    password: str,
    role: str,
    organization_id: str | None,
    must_change_password: bool = False,
    employee_id: str | None = None,
    department: str = "",
    designation: str = "",
    manager_user_id: str | None = None,
    profile_image: str | None = None,
    status: str = "active",
) -> dict[str, Any]:
    if role not in {"admin", "client", "super_admin", "organization_admin", "manager", "officer"}:
        raise ValueError("Choose a supported account role.")
    if status not in {"active", "disabled"}:
        raise ValueError("Choose a valid account status.")
    stored_role = "admin" if role in {"admin", "super_admin"} else "client"
    access_role = None if role in {"admin", "client"} else role
    if stored_role == "client" and not organization_id:
        raise ValueError("Employee accounts must be assigned to an organization.")
    if stored_role == "client" and organization_id == LEGACY_ORGANIZATION_ID:
        raise ValueError("Client accounts cannot be assigned to the protected legacy organization.")
    if stored_role == "admin" and organization_id:
        raise ValueError("Administrator accounts must not be assigned to a client organization.")
    normalized_email, _ = _normalized_email(email)
    password_hash = hash_password(password)
    now = _timestamp(_now())
    user_id = str(uuid.uuid4())
    with _connect() as connection:
        if connection.execute(
            "SELECT 1 FROM users WHERE email = ? COLLATE NOCASE",
            (normalized_email,),
        ).fetchone():
            raise HTTPException(status_code=409, detail="An account with this email already exists.")
        org_code = None
        if stored_role == "client":
            organization = connection.execute(
                "SELECT status, organization_code FROM organizations WHERE organization_id = ?",
                (organization_id,),
            ).fetchone()
            if organization is None or organization["status"] != "active":
                raise ValueError("Choose an active organization.")
            _validate_organization_email(connection, str(organization_id), normalized_email)
            org_code = str(organization["organization_code"])
            if manager_user_id:
                manager = connection.execute(
                    """
                    SELECT role, access_role, organization_id, status FROM users
                    WHERE user_id = ?
                    """,
                    (manager_user_id,),
                ).fetchone()
                if (
                    manager is None
                    or manager["organization_id"] != organization_id
                    or manager["status"] != "active"
                    or _effective_role(manager) not in {"manager", "organization_admin"}
                ):
                    raise ValueError("Select an active manager in the same organization.")
        if employee_id:
            employee_id = employee_id.strip().upper()
            if not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{2,31}", employee_id):
                raise ValueError("Enter a valid employee ID.")
            if connection.execute(
                "SELECT 1 FROM users WHERE employee_id = ?",
                (employee_id,),
            ).fetchone():
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "employee_id_exists",
                        "message": "That employee ID is already in use.",
                    },
                )
        if not employee_id:
            prefix_by_role = {
                "super_admin": "ADM",
                "admin": "ADM",
                "organization_admin": "ADM",
                "manager": "MGR",
                "officer": "OFF",
                "client": "OFF",
            }
            prefix = f"{org_code}-{prefix_by_role[role]}" if org_code else f"PLAT-{prefix_by_role[role]}"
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
            """
            INSERT INTO users
                (user_id, full_name, email, password_hash, role, access_role,
                 organization_id, employee_id, department, designation,
                 manager_user_id, profile_image, status, must_change_password,
                 created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                full_name.strip(),
                normalized_email,
                password_hash,
                stored_role,
                access_role,
                organization_id,
                employee_id.strip().upper(),
                department.strip(),
                designation.strip(),
                manager_user_id,
                profile_image,
                status,
                int(must_change_password),
                now,
                now,
            ),
        )
        row = connection.execute(
            """
            SELECT user_id, full_name, email, role, organization_id, status,
                   access_role, employee_id, department, designation,
                   manager_user_id, profile_image, must_change_password,
                   created_at, last_login, updated_at
            FROM users WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()
        if row is None:
            raise RuntimeError("The account could not be loaded after creation.")
        return _account_payload(row)


def list_organizations() -> list[dict[str, Any]]:
    with _connect() as connection:
        result = []
        for row in connection.execute(
            """
            SELECT o.*,
                   (SELECT group_concat(domain, ',') FROM organization_domains d
                    WHERE d.organization_id = o.organization_id) AS domain_list,
                   (SELECT COUNT(*) FROM users u
                    WHERE u.organization_id = o.organization_id) AS user_count,
                   (SELECT COUNT(*) FROM documents d
                    WHERE d.organization_id = o.organization_id) AS document_count
            FROM organizations o
            ORDER BY o.company_name COLLATE NOCASE
            """
        ).fetchall():
            organization = dict(row)
            organization["email_domains"] = (
                organization.pop("domain_list").split(",")
                if organization.get("domain_list")
                else []
            )
            result.append(organization)
        return result


def list_users(organization_id: str | None = None) -> list[dict[str, Any]]:
    with _connect() as connection:
        query = """
            SELECT u.user_id, u.full_name, u.email, u.role, u.access_role,
                   u.employee_id, u.department, u.designation, u.manager_user_id,
                   u.profile_image, u.organization_id,
                   u.status, u.must_change_password, u.created_at, u.last_login,
                   u.updated_at, o.company_name AS organization_name,
                   o.organization_code
            FROM users u LEFT JOIN organizations o USING (organization_id)
        """
        params: tuple[Any, ...] = ()
        if organization_id is not None:
            query += " WHERE u.organization_id = ?"
            params = (organization_id,)
        query += " ORDER BY u.created_at DESC"
        return [
            _account_payload(row)
            for row in connection.execute(query, params).fetchall()
        ]


def update_client_user(
    user_id: str,
    full_name: str,
    email: str,
    organization_id: str,
) -> dict[str, Any]:
    if not organization_id:
        raise ValueError("Choose an organization for this client account.")
    if organization_id == LEGACY_ORGANIZATION_ID:
        raise ValueError("Client accounts cannot be assigned to the protected legacy organization.")
    normalized_email, _ = _normalized_email(email)
    now = _timestamp(_now())
    with _connect() as connection:
        previous = connection.execute(
            "SELECT email, organization_id, access_role FROM users WHERE user_id = ? AND role = 'client'",
            (user_id,),
        ).fetchone()
        if previous is None:
            raise HTTPException(status_code=404, detail="Client account not found.")
        organization = connection.execute(
            "SELECT status FROM organizations WHERE organization_id = ?",
            (organization_id,),
        ).fetchone()
        if organization is None or organization["status"] != "active":
            raise ValueError("Choose an active organization.")
        normalized_email = _validate_organization_email(
            connection,
            organization_id,
            normalized_email,
        )
        try:
            cursor = connection.execute(
                """
                UPDATE users
                SET full_name = ?, email = ?, organization_id = ?, updated_at = ?
                WHERE user_id = ? AND role = 'client'
                """,
                (full_name.strip(), normalized_email, organization_id, now, user_id),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "email_already_exists",
                    "message": "An account with this email already exists.",
                },
            ) from exc
        if cursor.rowcount != 1:
            raise HTTPException(status_code=404, detail="Client account not found.")
        if (
            previous["email"].casefold() != normalized_email.casefold()
            or previous["organization_id"] != organization_id
        ):
            connection.execute(
                "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (now, user_id),
            )
        row = connection.execute(
            """
            SELECT u.user_id, u.full_name, u.email, u.role, u.access_role,
                   u.employee_id, u.department, u.designation, u.manager_user_id,
                   u.profile_image, u.organization_id,
                   u.status, u.must_change_password, u.created_at, u.last_login,
                   u.updated_at, o.company_name AS organization_name
            FROM users u LEFT JOIN organizations o USING (organization_id)
            WHERE u.user_id = ?
            """,
            (user_id,),
        ).fetchone()
        if row is None:
            raise RuntimeError("The client account could not be loaded after updating.")
        return _account_payload(row)


def update_employee_user(
    *,
    organization_id: str,
    user_id: str,
    full_name: str,
    email: str,
    department: str,
    designation: str,
    role: str,
    manager_user_id: str | None,
    profile_image: str | None,
) -> dict[str, Any]:
    if role not in {"manager", "officer"}:
        raise ValueError("Organization Admins can assign Manager or Officer roles.")
    normalized_email, _ = _normalized_email(email)
    now = _timestamp(_now())
    with _connect() as connection:
        account = connection.execute(
            """
            SELECT role, access_role, organization_id, employee_id
            FROM users WHERE user_id = ?
            """,
            (user_id,),
        ).fetchone()
        if (
            account is None
            or account["organization_id"] != organization_id
            or account["role"] != "client"
            or _effective_role(account) not in {"officer", "manager", "client"}
        ):
            raise HTTPException(status_code=404, detail="Employee account not found.")
        _validate_organization_email(connection, organization_id, normalized_email)
        if manager_user_id:
            manager = connection.execute(
                """
                SELECT role, access_role, organization_id, status FROM users
                WHERE user_id = ?
                """,
                (manager_user_id,),
            ).fetchone()
            if (
                manager is None
                or manager["organization_id"] != organization_id
                or manager["status"] != "active"
                or _effective_role(manager) not in {"manager", "organization_admin"}
                or manager_user_id == user_id
            ):
                raise ValueError("Select an active Manager in the same organization.")
        try:
            connection.execute(
                """
                UPDATE users
                SET full_name = ?, email = ?, department = ?, designation = ?,
                    access_role = ?, manager_user_id = ?, profile_image = ?,
                    updated_at = ?
                WHERE user_id = ? AND organization_id = ?
                """,
                (
                    full_name.strip(),
                    normalized_email,
                    department.strip(),
                    designation.strip(),
                    role,
                    manager_user_id,
                    profile_image,
                    now,
                    user_id,
                    organization_id,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "email_already_exists",
                    "message": "An account with this email already exists.",
                },
            ) from exc
        if account["employee_id"] is None:
            raise RuntimeError("The employee ID is missing and cannot be changed during profile updates.")
        connection.execute(
            "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
            (now, user_id),
        )
        row = connection.execute(
            """
            SELECT u.user_id, u.full_name, u.email, u.role, u.access_role,
                   u.employee_id, u.department, u.designation, u.manager_user_id,
                   u.profile_image, u.organization_id, u.status, u.must_change_password,
                   u.created_at, u.last_login, u.updated_at,
                   o.company_name AS organization_name, o.organization_code
            FROM users u LEFT JOIN organizations o USING (organization_id)
            WHERE u.user_id = ?
            """,
            (user_id,),
        ).fetchone()
        if row is None:
            raise RuntimeError("The employee could not be loaded after updating.")
        return _account_payload(row)


def employee_performance(organization_id: str) -> list[dict[str, Any]]:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT u.user_id, u.full_name, u.email, u.role, u.access_role,
                   u.employee_id, u.department, u.designation, u.manager_user_id,
                   u.profile_image, u.organization_id, u.status, u.created_at,
                   u.last_login, u.updated_at,
                   (SELECT COUNT(*) FROM documents d
                    WHERE d.uploaded_by_user_id = u.user_id) AS uploaded_document_count,
                   (SELECT COUNT(*) FROM documents d
                    WHERE d.reviewed_by_user_id = u.user_id) AS reviewed_document_count,
                   (SELECT COUNT(*) FROM documents d
                    WHERE d.approved_by_user_id = u.user_id) AS approved_document_count,
                   (SELECT COUNT(*) FROM documents d
                    WHERE d.uploaded_by_user_id = u.user_id
                      AND d.status IN ('Needs Review', 'Awaiting Approval', 'Correction Required')) AS pending_task_count,
                   (SELECT AVG(d.total_workflow_duration) FROM documents d
                    WHERE d.uploaded_by_user_id = u.user_id) AS average_processing_duration
            FROM users u
            WHERE u.organization_id = ?
            ORDER BY u.full_name COLLATE NOCASE
            """,
            (organization_id,),
        ).fetchall()
        return [_account_payload(row) | {
            "uploaded_document_count": int(row["uploaded_document_count"] or 0),
            "reviewed_document_count": int(row["reviewed_document_count"] or 0),
            "approved_document_count": int(row["approved_document_count"] or 0),
            "pending_task_count": int(row["pending_task_count"] or 0),
            "average_processing_duration": row["average_processing_duration"],
        } for row in rows]


def can_access_employee_document(user: dict[str, Any], owner_user_id: str | None) -> bool:
    role = str(user["role"])
    if role in {"admin", "super_admin", "organization_admin", "client"}:
        return True
    if not owner_user_id:
        return False
    if owner_user_id == user["user_id"]:
        return True
    if role != "manager":
        return False
    organization_id = user.get("organization_id")
    if not organization_id:
        return False
    with _connect() as connection:
        return connection.execute(
            """
            SELECT 1 FROM users
            WHERE user_id = ? AND organization_id = ? AND role = 'client'
            """,
            (owner_user_id, organization_id),
        ).fetchone() is not None


def permitted_employee_ids(user: dict[str, Any]) -> list[str] | None:
    if user["role"] in {"admin", "super_admin", "organization_admin", "client"}:
        return None
    if user["role"] == "officer":
        return [str(user["user_id"])]
    if user["role"] == "manager":
        return None
    return []


def set_employee_status(
    *,
    organization_id: str,
    user_id: str,
    status: str,
) -> None:
    with _connect() as connection:
        account = connection.execute(
            "SELECT organization_id, role, access_role FROM users WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    if (
        account is None
        or account["organization_id"] != organization_id
        or account["role"] != "client"
        or account["access_role"] not in {None, "manager", "officer"}
    ):
        raise HTTPException(status_code=404, detail="Employee account not found.")
    set_account_status("user", user_id, status)


def reset_client_password(user_id: str) -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    temporary_password = (
        secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ")
        + secrets.choice("abcdefghijkmnopqrstuvwxyz")
        + secrets.choice("23456789")
        + "".join(secrets.choice(alphabet) for _ in range(21))
    )
    password_hash = hash_password(temporary_password)
    now = _timestamp(_now())
    with _connect() as connection:
        cursor = connection.execute(
            """
            UPDATE users
            SET password_hash = ?, must_change_password = 1, updated_at = ?
            WHERE user_id = ? AND role = 'client'
            """,
            (password_hash, now, user_id),
        )
        if cursor.rowcount != 1:
            raise HTTPException(status_code=404, detail="Client account not found.")
        connection.execute(
            "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
            (now, user_id),
        )
    return temporary_password


def set_account_status(resource_type: str, resource_id: str, status: str) -> None:
    if status not in {"active", "disabled"}:
        raise ValueError("Account status must be active or disabled.")
    table, key = (
        ("users", "user_id")
        if resource_type == "user"
        else ("organizations", "organization_id")
    )
    if resource_type == "organization" and resource_id == "legacy-org" and status != "active":
        raise HTTPException(
            status_code=409,
            detail={"code": "legacy_organization_protected", "message": "Legacy records cannot be disabled."},
        )
    now = _timestamp(_now())
    with _connect() as connection:
        if resource_type == "user" and status == "disabled":
            account = connection.execute(
                "SELECT role, status FROM users WHERE user_id = ?",
                (resource_id,),
            ).fetchone()
            if (
                account is not None
                and account["role"] == "admin"
                and account["status"] == "active"
            ):
                admins = connection.execute(
                    "SELECT COUNT(*) FROM users WHERE role = 'admin' AND status = 'active'"
                ).fetchone()[0]
                if int(admins) <= 1:
                    raise HTTPException(
                        status_code=409,
                        detail={"code": "last_admin", "message": "The last active administrator cannot be disabled."},
                    )
        cursor = connection.execute(
            f"UPDATE {table} SET status = ?, updated_at = ? WHERE {key} = ?",
            (status, now, resource_id),
        )
        if cursor.rowcount != 1:
            raise HTTPException(status_code=404, detail="Account not found.")
        if status == "disabled":
            if resource_type == "user":
                connection.execute(
                    "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                    (now, resource_id),
                )
            else:
                connection.execute(
                    """
                    UPDATE sessions SET revoked_at = ?
                    WHERE user_id IN (SELECT user_id FROM users WHERE organization_id = ?)
                      AND revoked_at IS NULL
                    """,
                    (now, resource_id),
                )


def change_password(user_id: str, old_password: str, new_password: str) -> None:
    new_hash = hash_password(new_password)
    now = _timestamp(_now())
    with _connect() as connection:
        row = connection.execute(
            "SELECT password_hash FROM users WHERE user_id = ? AND status = 'active'",
            (user_id,),
        ).fetchone()
        if row is None or not verify_password(str(row["password_hash"]), old_password):
            raise HTTPException(
                status_code=400,
                detail={"code": "password_change_failed", "message": "Current password is incorrect."},
            )
        connection.execute(
            """
            UPDATE users
            SET password_hash = ?, must_change_password = 0, updated_at = ?
            WHERE user_id = ?
            """,
            (new_hash, now, user_id),
        )
        connection.execute(
            "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
            (now, user_id),
        )


def audit_logs(
    organization_id: str | None = None,
    limit: int = 100,
    *,
    user_id: str | None = None,
    action: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> list[dict[str, Any]]:
    with _connect() as connection:
        query = """
            SELECT a.audit_id, a.user_id, u.full_name AS user_name,
                   COALESCE(u.access_role, u.role) AS user_role,
                   u.email AS user_email, a.organization_id,
                   o.company_name AS organization_name, a.action,
                   a.resource_type, a.resource_id, a.occurred_at, a.result
            FROM audit_logs a
            LEFT JOIN users u ON u.user_id = a.user_id
            LEFT JOIN organizations o ON o.organization_id = a.organization_id
        """
        clauses: list[str] = []
        params: list[Any] = []
        if organization_id is not None:
            clauses.append("a.organization_id = ?")
            params.append(organization_id)
        if user_id is not None:
            clauses.append("a.user_id = ?")
            params.append(user_id)
        if action:
            clauses.append("a.action = ?")
            params.append(action)
        if date_from:
            clauses.append("substr(a.occurred_at, 1, 10) >= ?")
            params.append(date_from)
        if date_to:
            clauses.append("substr(a.occurred_at, 1, 10) <= ?")
            params.append(date_to)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY a.occurred_at DESC LIMIT ?"
        params.append(limit)
        return [
            dict(row)
            for row in connection.execute(query, params).fetchall()
        ]
