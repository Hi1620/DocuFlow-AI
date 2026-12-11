from __future__ import annotations

import asyncio
import logging
import sqlite3
import sys
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request

from backend.config import PROJECT_ROOT
from backend.security import get_current_user
from backend.services.restart_guard import restart_guard
from backend.services.system_status import get_system_status, inference_lock_status
from modules.database import check_database_connection, get_database_path

router = APIRouter(tags=["system"])
logger = logging.getLogger(__name__)
_RESTART_DRAIN_LEASE_SECONDS = 60
_RESTART_DRAIN_WAIT_SECONDS = 3
_ACTIVE_JOB_STATES = {"queued", "reading_document", "extracting", "validating"}


@router.get("/health")
def health() -> dict[str, object]:
    try:
        check_database_connection()
    except (OSError, sqlite3.Error) as exc:
        logger.error("Health database probe failed (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail={"code": "database_unavailable", "message": "Local database is unavailable."},
        ) from exc
    return {
        "data": {
            "status": "ok",
            "application": "DocuFlow AI API",
            "database": "available",
            "runtime": {
                "project_virtualenv": Path(sys.prefix).resolve()
                == (PROJECT_ROOT / ".venv").resolve()
            },
        }
    }


def _require_local_supervisor(request: Request) -> None:
    client_host = request.client.host if request.client else None
    if client_host not in {"127.0.0.1", "::1"} or request.headers.get("origin"):
        raise HTTPException(status_code=404, detail="Not found.")


def _database_writer_available() -> bool:
    path = get_database_path()
    try:
        connection = sqlite3.connect(path, timeout=0)
        try:
            connection.execute("PRAGMA busy_timeout = 0")
            connection.execute("BEGIN IMMEDIATE")
            connection.rollback()
        finally:
            connection.close()
    except (OSError, sqlite3.Error):
        return False
    return True


def _restart_is_safe() -> bool:
    from backend.routers.documents import processing_service

    if restart_guard.active_requests() > 0:
        return False
    if any(
        count > 0
        for state, count in processing_service.status_counts().items()
        if state in _ACTIVE_JOB_STATES
    ):
        return False
    if inference_lock_status() is not False:
        return False
    return _database_writer_available()


@router.post("/health/prepare-restart")
async def prepare_restart(request: Request) -> dict[str, object]:
    _require_local_supervisor(request)
    restart_guard.begin_drain(_RESTART_DRAIN_LEASE_SECONDS)
    deadline = time.monotonic() + _RESTART_DRAIN_WAIT_SECONDS
    while time.monotonic() < deadline:
        if _restart_is_safe():
            return {"data": {"safe_to_restart": True}}
        await asyncio.sleep(0.1)
    restart_guard.cancel_drain()
    raise HTTPException(
        status_code=409,
        detail={
            "code": "restart_not_safe",
            "message": "The API is busy; no restart was prepared.",
        },
    )


@router.post("/health/cancel-restart")
def cancel_restart(request: Request) -> dict[str, object]:
    _require_local_supervisor(request)
    restart_guard.cancel_drain()
    return {"data": {"draining": False}}


@router.get("/system/status")
def system_status(_: dict = Depends(get_current_user)) -> dict[str, object]:
    from backend.routers.documents import processing_service

    status = get_system_status()
    status["processing"]["job_status_counts"] = processing_service.status_counts()
    return {"data": status}
