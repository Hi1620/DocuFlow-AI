from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request

from backend.security import (
    audit,
    employee_performance,
    get_current_user,
    permitted_employee_ids,
    require_organization_admin,
)
from fastapi import HTTPException
from modules.database import (
    get_document_activity,
    get_document_events,
    get_metrics,
    query_documents,
)

router = APIRouter(
    prefix="/dashboard",
    tags=["dashboard"],
    dependencies=[Depends(get_current_user)],
)


@router.get("/summary")
def dashboard_summary(request: Request) -> dict[str, Any]:
    user = request.state.user
    organization_id = (
        None if user["role"] in {"admin", "super_admin"} else user["organization_id"]
    )
    user_id = (
        None
        if user["role"] in {
            "admin",
            "super_admin",
            "organization_admin",
            "manager",
            "client",
        }
        else user["user_id"]
    )
    if user["role"] in {"admin", "super_admin"}:
        audit(user, "view_global_analytics", "analytics", "summary")
    return {
        "data": get_metrics(
            organization_id=organization_id,
            user_id=str(user_id) if user_id else None,
        )
    }


@router.get("/activity")
def dashboard_activity(request: Request) -> dict[str, Any]:
    user = request.state.user
    organization_id = (
        None if user["role"] in {"admin", "super_admin"} else user["organization_id"]
    )
    user_id = (
        None
        if user["role"] in {
            "admin",
            "super_admin",
            "organization_admin",
            "manager",
            "client",
        }
        else user["user_id"]
    )
    if user["role"] in {"admin", "super_admin"}:
        audit(user, "view_global_analytics", "analytics", "activity")
    return {
        "data": get_document_activity(
            organization_id=organization_id,
            user_id=str(user_id) if user_id else None,
        )
    }


@router.get("/recent-documents")
def recent_documents(
    request: Request,
    limit: int = Query(default=10, ge=1, le=50),
) -> dict[str, Any]:
    user = request.state.user
    organization_id = (
        None if user["role"] in {"admin", "super_admin"} else user["organization_id"]
    )
    if user["role"] in {"admin", "super_admin"}:
        audit(user, "view_all_documents", "document", None)
    permitted_ids = permitted_employee_ids(user)
    result = query_documents(
        page=1,
        page_size=limit,
        organization_id=organization_id,
        user_ids=permitted_ids,
    )
    return {"data": result["items"]}


@router.get("/activity-history")
def dashboard_activity_history(request: Request, limit: int = Query(default=30, ge=1, le=100)) -> dict[str, Any]:
    user = request.state.user
    org_id = user.get("organization_id")
    if user["role"] in {"admin", "super_admin"}:
        audit(user, "view_global_activity", "activity", "history")
        activity = get_document_events(limit=limit)
    elif user["role"] == "organization_admin":
        activity = get_document_events(organization_id=str(org_id), limit=limit)
    elif user.get("user_id"):
        activity = get_document_events(
            organization_id=str(org_id),
            owner_user_id=(
                str(user["user_id"])
                if user["role"] != "manager"
                else None
            ),
            owner_user_ids=(
                permitted_employee_ids(user)
                if user["role"] == "manager"
                else None
            ),
            limit=limit,
        )
    else:
        activity = []
    return {"data": activity}


@router.get("/pending-tasks")
def dashboard_pending_tasks(
    request: Request,
    limit: int = Query(default=10, ge=1, le=50),
) -> dict[str, Any]:
    user = request.state.user
    organization_id = (
        None if user["role"] in {"admin", "super_admin"} else user["organization_id"]
    )
    statuses = (
        ("Awaiting Approval",)
        if user["role"] in {"client", "manager", "admin", "super_admin"}
        else ("Needs Review", "Correction Required")
    )
    pending = []
    for status in statuses:
        result = query_documents(
            status=status,
            page=1,
            page_size=limit,
            organization_id=organization_id,
            user_ids=permitted_employee_ids(user),
        )
        pending.extend(result["items"])
    pending.sort(
        key=lambda item: str(item.get("uploaded_at") or item.get("processed_at") or ""),
        reverse=True,
    )
    return {"data": pending[:limit]}


@router.get("/organization")
def organization_dashboard(
    user: dict[str, Any] = Depends(require_organization_admin),
) -> dict[str, Any]:
    from modules.database import get_admin_document_metrics

    organization_id = str(user["organization_id"])
    return {
        "data": {
            "employees": employee_performance(organization_id),
            "documents": get_admin_document_metrics(organization_id=organization_id),
            "activity": get_document_events(
                organization_id=organization_id,
                limit=50,
            ),
        }
    }


@router.get("/team")
def manager_team(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] != "manager":
        raise HTTPException(
            status_code=403,
            detail={"code": "manager_required", "message": "Manager access is required."},
        )
    employees = [
        item
        for item in employee_performance(str(user["organization_id"]))
        if item.get("manager_user_id") == user["user_id"]
    ]
    return {"data": employees}
