from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import sqlite3
import traceback
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.config import API_PREFIX, API_VERSION, APP_TITLE, CORS_ORIGINS
from backend.routers import auth, benchmarks, dashboard, documents, system
from backend.services.restart_guard import restart_guard
from modules.benchmark import BenchmarkError
from modules.database import (
    ApprovalError,
    DocumentNotFoundError,
    DuplicateDocumentError,
    StaleRevisionError,
    initialize_database,
)
from modules.excel_export import ExportNotAllowedError

logger = logging.getLogger("docuflow.api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    yield
    documents.processing_service.close()


app = FastAPI(
    title=APP_TITLE,
    version=API_VERSION,
    description=(
        "Authenticated API for DocuFlow AI document processing and organization-scoped "
        "analytics. Protected endpoints use an HttpOnly session cookie; all state-changing "
        "requests require the matching X-CSRF-Token header."
    ),
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(CORS_ORIGINS),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)

_RESTART_CONTROL_PATHS = {
    f"{API_PREFIX}/health/prepare-restart",
    f"{API_PREFIX}/health/cancel-restart",
}


@app.middleware("http")
async def protect_restart_drain(request: Request, call_next):
    if request.url.path in _RESTART_CONTROL_PATHS:
        return await call_next(request)
    if not restart_guard.try_begin_request():
        return _error(
            503,
            "api_restarting",
            "The local API is preparing a safe restart. Retry shortly.",
        )
    try:
        return await call_next(request)
    finally:
        restart_guard.end_request()


def _error(
    status_code: int,
    code: str,
    message: str,
    details: Any = None,
) -> JSONResponse:
    payload: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        payload["details"] = details
    return JSONResponse(
        status_code=status_code,
        content={"error": payload},
    )


@app.exception_handler(RequestValidationError)
async def request_validation_error(
    _: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    errors = [
        {
            "location": list(error.get("loc", ())),
            "message": error.get("msg", "Invalid request value."),
            "type": error.get("type"),
        }
        for error in exc.errors()
    ]
    return _error(422, "request_validation_error", "Request validation failed.", errors)


@app.exception_handler(StarletteHTTPException)
async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    if isinstance(exc.detail, dict):
        code = str(exc.detail.get("code") or "request_error")
        message = str(exc.detail.get("message") or "The request could not be completed.")
        details = {
            key: value
            for key, value in exc.detail.items()
            if key not in {"code", "message"}
        }
    else:
        code = "request_error"
        message = str(exc.detail)
        details = None
    return _error(exc.status_code, code, message, details)


@app.exception_handler(DocumentNotFoundError)
async def document_not_found(_: Request, exc: DocumentNotFoundError) -> JSONResponse:
    return _error(404, "document_not_found", str(exc) or "The document was not found.")


@app.exception_handler(DuplicateDocumentError)
async def duplicate_document(_: Request, exc: DuplicateDocumentError) -> JSONResponse:
    return _error(
        409,
        "duplicate_document",
        str(exc),
        {"existing_document_id": exc.existing_document_id},
    )


@app.exception_handler(StaleRevisionError)
async def stale_revision(_: Request, exc: StaleRevisionError) -> JSONResponse:
    return _error(409, "stale_revision", str(exc))


@app.exception_handler(ApprovalError)
async def approval_error(_: Request, exc: ApprovalError) -> JSONResponse:
    return _error(409, "approval_not_allowed", str(exc))


@app.exception_handler(ExportNotAllowedError)
async def export_not_allowed(_: Request, exc: ExportNotAllowedError) -> JSONResponse:
    return _error(409, "export_not_allowed", str(exc))


@app.exception_handler(BenchmarkError)
async def benchmark_error(_: Request, exc: BenchmarkError) -> JSONResponse:
    return _error(422, "benchmark_request_invalid", str(exc))


@app.exception_handler(ValueError)
async def invalid_value(_: Request, exc: ValueError) -> JSONResponse:
    return _error(422, "invalid_value", str(exc))


@app.exception_handler(sqlite3.Error)
async def database_error(_: Request, exc: sqlite3.Error) -> JSONResponse:
    logger.error(
        "Local database operation failed (%s)\n%s",
        type(exc).__name__,
        "".join(traceback.format_tb(exc.__traceback__)).rstrip(),
    )
    return _error(503, "database_unavailable", "The local database is unavailable.")


@app.exception_handler(Exception)
async def unhandled_error(_: Request, exc: Exception) -> JSONResponse:
    logger.error(
        "API request failed (%s)\n%s",
        type(exc).__name__,
        "".join(traceback.format_tb(exc.__traceback__)).rstrip(),
    )
    return _error(
        500,
        "internal_error",
        "The local API could not complete the request.",
    )


app.include_router(system.router, prefix=API_PREFIX)
app.include_router(auth.router, prefix=API_PREFIX)
app.include_router(auth.admin_router, prefix=API_PREFIX)
app.include_router(auth.organization_router, prefix=API_PREFIX)
app.include_router(dashboard.router, prefix=API_PREFIX)
app.include_router(documents.router, prefix=API_PREFIX)
app.include_router(benchmarks.router, prefix=API_PREFIX)
