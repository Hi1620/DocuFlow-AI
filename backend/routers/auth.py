from __future__ import annotations

import base64
from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from modules.database import (
    delete_organization_seal,
    delete_user_signature,
    get_organization_seal,
    get_user_signature,
    organization_external_ai_enabled,
    save_organization_seal,
    save_user_signature,
    set_organization_external_ai_enabled,
)
from modules.benchmark import list_benchmark_runs, summarize_benchmarks
from modules.database import (
    get_admin_document_metrics,
    get_document_events,
    get_monthly_document_activity,
    get_organization_document_comparison,
)
from backend.services.copilot import (
    answer_copilot_question,
    maybe_answer_business_guidance,
)
from modules.gemini_backup import (
    GeminiBackupError,
    configuration_status as gemini_configuration_status,
    test_connection as test_gemini_connection,
)

from backend.security import (
    audit,
    authenticate,
    change_password,
    clear_session_cookies,
    decode_image_data,
    create_organization,
    create_session,
    create_user,
    get_current_user,
    issue_csrf_cookie,
    list_organizations,
    list_users,
    audit_logs,
    employee_performance,
    require_admin,
    require_organization_admin,
    require_super_admin,
    reset_client_password,
    revoke_session,
    set_account_status,
    set_employee_status,
    set_session_cookies,
    update_client_user,
    update_employee_user,
    update_organization_domains,
    update_organization,
    validate_login_csrf,
)

router = APIRouter(prefix="/auth", tags=["authentication"])
admin_router = APIRouter(prefix="/admin", tags=["administration"])
organization_router = APIRouter(prefix="/organization", tags=["organization"])


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)
    selected_role: Literal["admin", "client", "employee"] = "employee"


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class ImageDataRequest(BaseModel):
    image_data: str = Field(min_length=32, max_length=700000)


class OrganizationRequest(BaseModel):
    company_name: str = Field(min_length=1, max_length=160)
    contact_email: str = Field(default="", max_length=254)
    organization_code: str = Field(min_length=2, max_length=16)
    allowed_email_domains: list[str] = Field(min_length=1, max_length=20)
    logo_url: str | None = Field(default=None, max_length=2048)


class ClientUpdateRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=160)
    email: str = Field(min_length=3, max_length=254)
    organization_id: str = Field(min_length=1, max_length=64)


class UserRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=160)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=128)
    role: Literal["client", "manager", "officer", "organization_admin", "super_admin"]
    organization_id: str | None = None
    employee_id: str | None = Field(default=None, max_length=32)
    department: str = Field(default="", max_length=120)
    designation: str = Field(default="", max_length=120)
    manager_user_id: str | None = None
    profile_image: str | None = Field(default=None, max_length=2048)
    status: Literal["active", "disabled"] = "active"


class EmployeeRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=160)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=12, max_length=128)
    role: Literal["manager", "officer"]
    department: str = Field(default="", max_length=120)
    designation: str = Field(default="", max_length=120)
    manager_user_id: str | None = None
    profile_image: str | None = Field(default=None, max_length=2048)


class EmployeeUpdateRequest(BaseModel):
    full_name: str = Field(min_length=1, max_length=160)
    email: str = Field(min_length=3, max_length=254)
    role: Literal["manager", "officer"]
    department: str = Field(default="", max_length=120)
    designation: str = Field(default="", max_length=120)
    manager_user_id: str | None = None
    profile_image: str | None = Field(default=None, max_length=2048)


class OrganizationDomainsRequest(BaseModel):
    allowed_email_domains: list[str] = Field(min_length=1, max_length=20)


class AccountStatusRequest(BaseModel):
    status: Literal["active", "disabled"]


class OrganizationUpdateRequest(BaseModel):
    company_name: str = Field(min_length=1, max_length=160)
    contact_email: str = Field(default="", max_length=254)
    allowed_email_domains: list[str] | None = Field(default=None, max_length=20)


class CopilotRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    organization_name: str | None = Field(default=None, max_length=160)
    employee_name: str | None = Field(default=None, max_length=160)
    status: str | None = Field(default=None, max_length=32)
    date_from: str | None = Field(default=None, max_length=10)
    date_to: str | None = Field(default=None, max_length=10)


class OrganizationExternalAIRequest(BaseModel):
    enabled: bool


@router.get("/csrf")
def csrf_token(request: Request, response: Response) -> dict[str, Any]:
    return {"data": {"csrf_token": issue_csrf_cookie(response, request)}}


@router.post("/login")
def login(request: Request, body: LoginRequest, response: Response) -> dict[str, Any]:
    validate_login_csrf(request)
    try:
        user_record = authenticate(
            body.email,
            body.password,
            request.client.host if request.client else "unknown",
        )
    except HTTPException as exc:
        if exc.status_code == 401:
            audit(None, "login", "session", None, result="failure")
        raise
    user_role = user_record["role"]
    role_matches = (
        user_role in {"admin", "super_admin"} and body.selected_role == "admin"
    ) or (
        user_role in {"client", "officer", "manager", "organization_admin"}
        and body.selected_role in {"client", "employee"}
    )
    if not role_matches:
        audit(
            None,
            "login",
            "session",
            None,
            result="role_mismatch",
        )
        raise HTTPException(
            status_code=401,
            detail={"code": "invalid_credentials", "message": "Email or password is incorrect."},
        )
    token, csrf_value, user = create_session(str(user_record["user_id"]))
    set_session_cookies(response, token, csrf_value, request)
    audit(user, "login", "session", None)
    return {"data": {"user": user}}


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    revoke_session(str(user["session_id"]))
    audit(user, "logout", "session", str(user["session_id"]))
    clear_session_cookies(response, request)
    return {"data": {"logged_out": True}}


@router.get("/me")
def me(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"data": {"user": {key: value for key, value in user.items() if key != "session_id"}}}


def _image_response(asset: dict[str, Any] | None) -> dict[str, Any] | None:
    if asset is None:
        return None
    image_data = asset.get("image_data")
    mime_type = asset.get("mime_type")
    if not image_data or mime_type not in {"image/png", "image/jpeg"}:
        return None
    return {
        "image_data": f"data:{mime_type};base64,{base64.b64encode(image_data).decode('ascii')}",
        "mime_type": mime_type,
        "updated_at": asset.get("updated_at"),
    }


@router.get("/signature")
def employee_signature(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] not in {
        "client",
        "officer",
        "manager",
        "organization_admin",
        "admin",
        "super_admin",
    } or (not user.get("organization_id") and user["role"] not in {"admin", "super_admin"}):
        raise HTTPException(
            status_code=403,
            detail={"code": "employee_signature_forbidden", "message": "An employee account is required."},
        )
    return {"data": _image_response(get_user_signature(str(user["user_id"])))}


@router.put("/signature")
def update_employee_signature(
    body: ImageDataRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if user["role"] not in {
        "client",
        "officer",
        "manager",
        "organization_admin",
        "admin",
        "super_admin",
    } or (not user.get("organization_id") and user["role"] not in {"admin", "super_admin"}):
        raise HTTPException(
            status_code=403,
            detail={"code": "employee_signature_forbidden", "message": "An employee account is required."},
        )
    try:
        image_data, mime_type = decode_image_data(body.image_data)
        save_user_signature(
            user_id=str(user["user_id"]),
            organization_id=(
                str(user["organization_id"])
                if user.get("organization_id")
                else None
            ),
            image_data=image_data,
            mime_type=mime_type,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_signature_image", "message": str(exc)},
        ) from exc
    audit(user, "update_employee_signature", "user_signature", str(user["user_id"]))
    return {"data": _image_response(get_user_signature(str(user["user_id"])))}


@router.delete("/signature")
def remove_employee_signature(
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if user["role"] not in {
        "client",
        "officer",
        "manager",
        "organization_admin",
        "admin",
        "super_admin",
    } or (not user.get("organization_id") and user["role"] not in {"admin", "super_admin"}):
        raise HTTPException(
            status_code=403,
            detail={"code": "employee_signature_forbidden", "message": "An employee account is required."},
        )
    delete_user_signature(str(user["user_id"]))
    audit(user, "remove_employee_signature", "user_signature", str(user["user_id"]))
    return {"data": {"removed": True}}


@admin_router.get("/organization/seal")
def organization_seal(
    user: dict[str, Any] = Depends(require_organization_admin),
) -> dict[str, Any]:
    return {"data": _image_response(get_organization_seal(str(user["organization_id"])))}


@admin_router.put("/organization/seal")
def update_organization_seal(
    body: ImageDataRequest,
    user: dict[str, Any] = Depends(require_organization_admin),
) -> dict[str, Any]:
    try:
        image_data, mime_type = decode_image_data(body.image_data)
        save_organization_seal(
            organization_id=str(user["organization_id"]),
            updated_by_user_id=str(user["user_id"]),
            image_data=image_data,
            mime_type=mime_type,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_company_seal", "message": str(exc)},
        ) from exc
    audit(
        user,
        "update_organization_seal",
        "organization_seal",
        str(user["organization_id"]),
        organization_id=str(user["organization_id"]),
    )
    return {"data": _image_response(get_organization_seal(str(user["organization_id"])))}


@admin_router.delete("/organization/seal")
def remove_organization_seal(
    user: dict[str, Any] = Depends(require_organization_admin),
) -> dict[str, Any]:
    delete_organization_seal(str(user["organization_id"]))
    audit(
        user,
        "remove_organization_seal",
        "organization_seal",
        str(user["organization_id"]),
        organization_id=str(user["organization_id"]),
    )
    return {"data": {"removed": True}}


@router.post("/change-password")
def password_change(
    request: Request,
    body: ChangePasswordRequest,
    response: Response,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    change_password(
        str(user["user_id"]),
        body.current_password,
        body.new_password,
    )
    audit(user, "change_password", "user", str(user["user_id"]))
    clear_session_cookies(response, request)
    return {"data": {"password_changed": True, "reauthentication_required": True}}


@admin_router.get("/organizations")
def organizations(user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    audit(user, "list_organizations", "organization", None)
    return {"data": list_organizations()}


def _require_copilot_super_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] not in {"admin", "super_admin"}:
        raise HTTPException(
            status_code=403,
            detail={"code": "copilot_super_admin_required", "message": "DocuFlow Copilot is restricted to Super Admin users."},
        )
    return user


@admin_router.get("/copilot/status")
def copilot_status(user: dict[str, Any] = Depends(_require_copilot_super_admin)) -> dict[str, Any]:
    from backend.services.system_status import get_system_status

    system = get_system_status()
    online = bool(
        system["application"]["available"]
        and system["database"]["available"]
    )
    audit(user, "view_copilot_status", "copilot", "DocuFlow Copilot")
    return {
        "data": {
            "online": online,
            "status": "Online" if online else "Offline",
            "model_name": system["ollama"]["model_name"],
            "ollama_available": bool(system["ollama"]["connected"] and system["ollama"]["model_available"]),
            "memory_sufficient": system["memory"]["sufficient_for_inference"],
        }
    }


@admin_router.get("/gemini-backup/status")
def gemini_backup_status(
    user: dict[str, Any] = Depends(_require_copilot_super_admin),
) -> dict[str, Any]:
    del user
    return {"data": gemini_configuration_status()}


@admin_router.post("/gemini-backup/test")
def gemini_backup_test(
    user: dict[str, Any] = Depends(_require_copilot_super_admin),
) -> dict[str, Any]:
    try:
        connected = test_gemini_connection()
    except GeminiBackupError as exc:
        audit(
            user,
            "test_gemini_backup_connection",
            "ai_provider",
            "gemini",
            result="failure",
        )
        raise HTTPException(
            status_code=503,
            detail={
                "code": "gemini_backup_unavailable",
                "message": str(exc),
            },
        ) from exc
    audit(
        user,
        "test_gemini_backup_connection",
        "ai_provider",
        "gemini",
        result="success" if connected else "failure",
    )
    if not connected:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "gemini_backup_test_failed",
                "message": "Gemini did not confirm the fictional connection test.",
            },
        )
    return {"data": {"connected": True}}


@organization_router.get("/external-ai")
def get_external_ai_permission(
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    organization_id = user.get("organization_id")
    organization_enabled = bool(
        organization_id
        and organization_external_ai_enabled(str(organization_id))
    )
    configuration = gemini_configuration_status()
    globally_available = bool(
        configuration["enabled"] and configuration["configured"]
    )
    return {
        "data": {
            "organization_enabled": organization_enabled,
            "backup_enabled": globally_available,
            "can_authorize_document": organization_enabled and globally_available,
        }
    }


@organization_router.put("/external-ai")
def set_external_ai_permission(
    body: OrganizationExternalAIRequest,
    user: dict[str, Any] = Depends(require_organization_admin),
) -> dict[str, Any]:
    organization_id = str(user["organization_id"])
    enabled = set_organization_external_ai_enabled(
        organization_id,
        body.enabled,
    )
    audit(
        user,
        "set_external_ai_permission",
        "organization",
        organization_id,
        result="success",
    )
    return {"data": {"organization_enabled": enabled}}


@organization_router.get("/reports/productivity")
def organization_productivity_report(
    period: Literal["current_week", "previous_week", "custom"] = "current_week",
    date_from: str | None = None,
    date_to: str | None = None,
    user: dict[str, Any] = Depends(require_organization_admin),
) -> dict[str, Any]:
    from backend.services.productivity import get_weekly_productivity_report

    organization_id = str(user["organization_id"])
    try:
        report = get_weekly_productivity_report(
            period=period,
            date_from=date_from,
            date_to=date_to,
            organization_id=organization_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_productivity_range",
                "message": str(exc),
            },
        ) from exc
    audit(user, "view_organization_productivity", "analytics", organization_id)
    return {"data": report}


@admin_router.post("/copilot/chat")
def copilot_chat(
    body: CopilotRequest,
    user: dict[str, Any] = Depends(_require_copilot_super_admin),
) -> dict[str, Any]:
    audit(user, "ask_copilot", "copilot", "DocuFlow Copilot")
    result = answer_copilot_question(
        body.question,
        organization_name=body.organization_name,
        employee_name=body.employee_name,
        status=body.status,
        date_from=body.date_from,
        date_to=body.date_to,
    )
    result = maybe_answer_business_guidance(body.question, result)
    return {"data": result}


@admin_router.get("/overview")
def admin_overview(user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    from backend.routers.documents import processing_service

    audit(user, "view_global_analytics", "analytics", "overview")
    organization_rows = list_organizations()
    user_rows = list_users()
    clients = [account for account in user_rows if account["organization_id"] is not None]
    documents = get_admin_document_metrics()
    benchmarks = summarize_benchmarks(list_benchmark_runs())
    processing = processing_service.status_counts()
    recent_client_activity = [
        item for item in audit_logs(limit=50)
        if item.get("user_role") in {"client", "officer", "manager", "organization_admin"}
    ][:8]
    return {
        "data": {
            "organizations": {
                "total": len(organization_rows),
                "active": sum(item["status"] == "active" for item in organization_rows),
                "disabled": sum(item["status"] == "disabled" for item in organization_rows),
            },
            "clients": {
                "total": len(clients),
                "active": sum(item["status"] == "active" for item in clients),
                "disabled": sum(item["status"] == "disabled" for item in clients),
            },
            "documents": documents,
            "benchmark": benchmarks,
            "processing_failures": processing.get("failed", 0),
            "processing_failures_available": True,
            "processing_failure_scope": "recent in-memory jobs only",
            "processing_activity": processing,
            "monthly_activity": get_monthly_document_activity(),
            "organization_comparison": get_organization_document_comparison(),
            "recent_client_activity": recent_client_activity,
        }
    }


@admin_router.post("/organizations", status_code=201)
def add_organization(
    body: OrganizationRequest,
    user: dict[str, Any] = Depends(require_super_admin),
) -> dict[str, Any]:
    organization = create_organization(
        body.company_name,
        body.contact_email,
        organization_code=body.organization_code,
        email_domains=body.allowed_email_domains,
        logo_url=body.logo_url,
    )
    audit(user, "create_organization", "organization", organization["organization_id"])
    return {"data": organization}


@admin_router.patch("/organizations/{organization_id}")
def edit_organization(
    organization_id: str,
    body: OrganizationUpdateRequest,
    user: dict[str, Any] = Depends(require_super_admin),
) -> dict[str, Any]:
    organization = update_organization(
        organization_id,
        body.company_name,
        body.contact_email,
    )
    if body.allowed_email_domains is not None:
        organization["email_domains"] = update_organization_domains(
            organization_id,
            body.allowed_email_domains,
        )
    audit(user, "update_organization", "organization", organization_id)
    return {"data": organization}


@admin_router.patch("/organizations/{organization_id}/status")
def organization_status(
    organization_id: str,
    body: AccountStatusRequest,
    user: dict[str, Any] = Depends(require_super_admin),
) -> dict[str, Any]:
    set_account_status("organization", organization_id, body.status)
    audit(user, "set_organization_status", "organization", organization_id)
    return {"data": {"organization_id": organization_id, "status": body.status}}


@admin_router.put("/organizations/{organization_id}/domains")
def organization_domains(
    organization_id: str,
    body: OrganizationDomainsRequest,
    user: dict[str, Any] = Depends(require_super_admin),
) -> dict[str, Any]:
    domains = update_organization_domains(organization_id, body.allowed_email_domains)
    audit(user, "update_organization_domains", "organization", organization_id)
    return {"data": {"organization_id": organization_id, "allowed_email_domains": domains}}


@admin_router.get("/users")
def users(user: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    audit(user, "list_users", "user", None)
    return {"data": list_users()}


@admin_router.get("/progress")
def client_progress(
    organization_id: str | None = None,
    user_id: str | None = None,
    period: Literal["daily", "weekly", "monthly"] = "monthly",
    user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    from backend.routers.documents import processing_service

    selected_user = None
    accounts = list_users()
    if user_id:
        selected_user = next(
            (
                item for item in accounts
                if item["user_id"] == user_id
                and item["role"] in {"client", "officer", "manager", "organization_admin"}
            ),
            None,
        )
        if selected_user is None:
            raise HTTPException(status_code=404, detail="Client account not found.")
        if organization_id and organization_id != selected_user["organization_id"]:
            raise HTTPException(status_code=404, detail="Client account not found.")
        organization_id = str(selected_user["organization_id"])
    if not organization_id:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "organization_required",
                "message": "Select an organization or client account.",
            },
        )
    organization = next(
        (
            item for item in list_organizations()
            if item["organization_id"] == organization_id
        ),
        None,
    )
    if organization is None:
        raise HTTPException(status_code=404, detail="Organization not found.")
    days = {"daily": 1, "weekly": 7, "monthly": 30}[period]
    date_from = (datetime.now(timezone.utc).date() - timedelta(days=days - 1)).isoformat()
    metrics = get_admin_document_metrics(
        organization_id=organization_id,
        date_from=date_from,
    )
    activity = audit_logs(
        organization_id=organization_id,
        user_id=user_id,
        date_from=date_from,
        limit=100,
    )
    scoped_runs = [
        run
        for run in list_benchmark_runs(organization_id=organization_id)
        if str(run.get("completed_at") or run.get("started_at") or "")[:10] >= date_from
    ]
    benchmarks = summarize_benchmarks(scoped_runs)
    audit(user, "view_client_progress", "organization", organization_id)
    return {
        "data": {
            "organization": organization,
            "selected_user": selected_user,
            "assigned_users": [
                account for account in accounts
                if account["organization_id"] == organization_id
                and account["role"] in {"client", "officer", "manager", "organization_admin"}
            ],
            "period": period,
            "date_from": date_from,
            "documents": metrics,
            "benchmark": benchmarks,
            "recent_activity": activity,
            "processing_activity": processing_service.status_counts(organization_id),
            "document_attribution_available": False,
            "attribution_note": (
                "Document processing and approval history is organization-wide; "
                "historical records do not identify the individual employee."
            ),
        }
    }


@admin_router.get("/reports")
def global_reports(
    date_from: str | None = None,
    date_to: str | None = None,
    user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    from backend.routers.documents import processing_service

    if date_from:
        date.fromisoformat(date_from)
    if date_to:
        date.fromisoformat(date_to)
    if date_from and date_to and date_from > date_to:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_date_range",
                "message": "The start date must not be after the end date.",
            },
        )
    benchmark_runs = [
        run
        for run in list_benchmark_runs()
        if (not date_from or str(run.get("completed_at") or run.get("started_at") or "")[:10] >= date_from)
        and (not date_to or str(run.get("completed_at") or run.get("started_at") or "")[:10] <= date_to)
    ]
    audit(user, "view_global_analytics", "analytics", "reports")
    return {
        "data": {
            "documents": get_admin_document_metrics(
                date_from=date_from,
                date_to=date_to,
            ),
            "monthly_activity": get_monthly_document_activity(
                date_from=date_from,
                date_to=date_to,
            ),
            "organization_comparison": get_organization_document_comparison(
                date_from=date_from,
                date_to=date_to,
            ),
            "benchmark": summarize_benchmarks(benchmark_runs),
            "processing_activity": processing_service.status_counts(),
            "business_impact": {
                "available": False,
                "reason": "Platform-wide projection assumptions have not been configured.",
            },
        }
    }


@admin_router.get("/reports/productivity")
def global_productivity_report(
    period: Literal["current_week", "previous_week", "custom"] = "current_week",
    date_from: str | None = None,
    date_to: str | None = None,
    organization_id: str | None = None,
    user: dict[str, Any] = Depends(require_super_admin),
) -> dict[str, Any]:
    from backend.services.productivity import get_weekly_productivity_report

    if organization_id and not any(
        organization["organization_id"] == organization_id
        for organization in list_organizations()
    ):
        raise HTTPException(
            status_code=404,
            detail={
                "code": "organization_not_found",
                "message": "The selected organization was not found.",
            },
        )
    try:
        report = get_weekly_productivity_report(
            period=period,
            date_from=date_from,
            date_to=date_to,
            organization_id=organization_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_productivity_range",
                "message": str(exc),
            },
        ) from exc
    audit(
        user,
        "view_global_productivity",
        "analytics",
        organization_id or "all-organizations",
    )
    return {"data": report}


@admin_router.post("/users", status_code=201)
def add_user(
    body: UserRequest,
    user: dict[str, Any] = Depends(require_super_admin),
) -> dict[str, Any]:
    assigned_role = "officer" if body.role == "client" else body.role
    created = create_user(
        full_name=body.full_name,
        email=body.email,
        password=body.password,
        role=assigned_role,
        organization_id=body.organization_id,
        must_change_password=assigned_role in {
            "client",
            "organization_admin",
            "manager",
            "officer",
        },
        employee_id=body.employee_id,
        department=body.department,
        designation=body.designation,
        manager_user_id=body.manager_user_id,
        profile_image=body.profile_image,
        status=body.status,
    )
    audit(user, "create_user", "user", created["user_id"], organization_id=created["organization_id"])
    return {"data": created}


@admin_router.patch("/users/{user_id}")
def edit_client(
    user_id: str,
    body: ClientUpdateRequest,
    user: dict[str, Any] = Depends(require_super_admin),
) -> dict[str, Any]:
    updated = update_client_user(
        user_id,
        body.full_name,
        body.email,
        body.organization_id,
    )
    audit(
        user,
        "update_client",
        "user",
        user_id,
        organization_id=body.organization_id,
    )
    return {"data": updated}


@admin_router.post("/users/{user_id}/reset-password")
def reset_client_password_endpoint(
    user_id: str,
    user: dict[str, Any] = Depends(require_super_admin),
) -> dict[str, Any]:
    temporary_password = reset_client_password(user_id)
    audit(user, "reset_client_password", "user", user_id)
    return {"data": {"user_id": user_id, "temporary_password": temporary_password}}


@admin_router.patch("/users/{user_id}/status")
def user_status(
    user_id: str,
    body: AccountStatusRequest,
    user: dict[str, Any] = Depends(require_super_admin),
) -> dict[str, Any]:
    if user_id == user["user_id"] and body.status == "disabled":
        raise HTTPException(
            status_code=409,
            detail={"code": "cannot_disable_self", "message": "You cannot disable your own administrator account."},
        )
    set_account_status("user", user_id, body.status)
    audit(user, "set_user_status", "user", user_id)
    return {"data": {"user_id": user_id, "status": body.status}}


@admin_router.get("/audit-logs")
def get_audit_logs(
    limit: int = 100,
    user_id: str | None = None,
    organization_id: str | None = None,
    action: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    user: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    if not 1 <= limit <= 500:
        raise HTTPException(status_code=422, detail="Limit must be between 1 and 500.")
    if date_from:
        date.fromisoformat(date_from)
    if date_to:
        date.fromisoformat(date_to)
    if date_from and date_to and date_from > date_to:
        raise HTTPException(
            status_code=422,
            detail="The start date must not be after the end date.",
        )
    audit(user, "view_audit_logs", "audit_log", None)
    return {
        "data": audit_logs(
            limit=limit,
            user_id=user_id,
            organization_id=organization_id,
            action=action,
            date_from=date_from,
            date_to=date_to,
        )
    }


@admin_router.get("/employees")
def organization_employees(
    department: str | None = None,
    role: Literal["manager", "officer"] | None = None,
    search: str | None = None,
    user: dict[str, Any] = Depends(require_organization_admin),
) -> dict[str, Any]:
    employees = [
        item for item in employee_performance(str(user["organization_id"]))
        if item["role"] in {"manager", "officer", "client"}
    ]
    if department:
        employees = [item for item in employees if item["department"].casefold() == department.casefold()]
    if role:
        employees = [item for item in employees if item["role"] == role]
    if search:
        term = search.strip().casefold()
        employees = [
            item for item in employees
            if term in item["full_name"].casefold()
            or term in item["email"].casefold()
            or term in item["employee_id"].casefold()
        ]
    return {"data": employees}


@admin_router.get("/employees/{user_id}/activity")
def employee_activity(
    user_id: str,
    user: dict[str, Any] = Depends(require_organization_admin),
) -> dict[str, Any]:
    employee = next(
        (
            item for item in employee_performance(str(user["organization_id"]))
            if item["user_id"] == user_id
        ),
        None,
    )
    if employee is None:
        raise HTTPException(status_code=404, detail="Employee account not found.")
    audit(user, "view_employee_activity", "user", user_id)
    return {
        "data": get_document_events(
            organization_id=str(user["organization_id"]),
            owner_user_id=user_id,
            limit=100,
        )
    }


@admin_router.post("/employees", status_code=201)
def add_employee(
    body: EmployeeRequest,
    user: dict[str, Any] = Depends(require_organization_admin),
) -> dict[str, Any]:
    created = create_user(
        full_name=body.full_name,
        email=body.email,
        password=body.password,
        role=body.role,
        organization_id=str(user["organization_id"]),
        must_change_password=True,
        department=body.department,
        designation=body.designation,
        manager_user_id=body.manager_user_id,
        profile_image=body.profile_image,
    )
    audit(
        user,
        "create_employee",
        "user",
        created["user_id"],
        organization_id=str(user["organization_id"]),
    )
    return {"data": created}


@admin_router.patch("/employees/{user_id}")
def edit_employee(
    user_id: str,
    body: EmployeeUpdateRequest,
    user: dict[str, Any] = Depends(require_organization_admin),
) -> dict[str, Any]:
    updated = update_employee_user(
        organization_id=str(user["organization_id"]),
        user_id=user_id,
        full_name=body.full_name,
        email=body.email,
        department=body.department,
        designation=body.designation,
        role=body.role,
        manager_user_id=body.manager_user_id,
        profile_image=body.profile_image,
    )
    audit(
        user,
        "update_employee",
        "user",
        user_id,
        organization_id=str(user["organization_id"]),
    )
    return {"data": updated}


@admin_router.patch("/employees/{user_id}/status")
def employee_status(
    user_id: str,
    body: AccountStatusRequest,
    user: dict[str, Any] = Depends(require_organization_admin),
) -> dict[str, Any]:
    if user_id == user["user_id"] and body.status == "disabled":
        raise HTTPException(
            status_code=409,
            detail={"code": "cannot_disable_self", "message": "You cannot deactivate your own account."},
        )
    set_employee_status(
        organization_id=str(user["organization_id"]),
        user_id=user_id,
        status=body.status,
    )
    audit(
        user,
        "set_employee_status",
        "user",
        user_id,
        organization_id=str(user["organization_id"]),
    )
    return {"data": {"user_id": user_id, "status": body.status}}
