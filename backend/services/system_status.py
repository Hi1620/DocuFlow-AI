from __future__ import annotations

import ctypes
import logging
import os
import sqlite3
from typing import Any

from backend.config import MIN_INFERENCE_MEMORY_BYTES
from modules.ai_engine import (
    OLLAMA_MODEL,
    OllamaError,
    check_ollama_connection,
    get_ollama_timeout_seconds,
    inspect_model_loaded,
)
from modules.database import check_database_connection
from modules.local_inference_lock import LocalInferenceFileLock

logger = logging.getLogger(__name__)


def available_memory_bytes() -> int | None:
    if os.name == "nt":
        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_ulong),
                ("memory_load", ctypes.c_ulong),
                ("total_physical", ctypes.c_ulonglong),
                ("available_physical", ctypes.c_ulonglong),
                ("total_page_file", ctypes.c_ulonglong),
                ("available_page_file", ctypes.c_ulonglong),
                ("total_virtual", ctypes.c_ulonglong),
                ("available_virtual", ctypes.c_ulonglong),
                ("available_extended_virtual", ctypes.c_ulonglong),
            ]

        status = MemoryStatus()
        status.length = ctypes.sizeof(MemoryStatus)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.available_physical)
        return None

    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
        available_pages = os.sysconf("SC_AVPHYS_PAGES")
    except (AttributeError, OSError, ValueError):
        return None
    return int(page_size * available_pages)


def inference_lock_status() -> bool | None:
    probe = LocalInferenceFileLock()
    try:
        acquired = probe.acquire(0)
    except OSError:
        return None
    if acquired:
        probe.release()
        return False
    return True


def get_system_status() -> dict[str, Any]:
    ollama = check_ollama_connection()
    model_loaded = inspect_model_loaded(OLLAMA_MODEL)
    available = available_memory_bytes()
    minimum = MIN_INFERENCE_MEMORY_BYTES
    configured_minimum = os.environ.get("DOCUFLOW_MIN_INFERENCE_MEMORY_BYTES")
    if configured_minimum is not None:
        try:
            parsed_minimum = int(configured_minimum)
            if parsed_minimum > 0:
                minimum = parsed_minimum
        except ValueError:
            pass

    database_error = None
    try:
        check_database_connection()
        database_available = True
    except (OSError, sqlite3.Error) as exc:
        logger.error("System status database probe failed (%s)", type(exc).__name__)
        database_available = False
        database_error = type(exc).__name__

    timeout_error = None
    try:
        timeout_seconds = get_ollama_timeout_seconds()
    except OllamaError as exc:
        timeout_seconds = None
        timeout_error = str(exc)

    return {
        "application": {"available": True},
        "database": {
            "available": database_available,
            "error": database_error,
        },
        "ollama": {
            "connected": ollama.connected,
            "model_available": ollama.model_available,
            "model_loaded": model_loaded,
            "model_name": OLLAMA_MODEL,
            "message": ollama.message,
            "inference_in_progress": inference_lock_status(),
        },
        "memory": {
            "available_bytes": available,
            "minimum_recommended_bytes": minimum,
            "sufficient_for_inference": (
                None if available is None else available >= minimum
            ),
            "assessment": "heuristic",
        },
        "processing": {
            "timeout_seconds": timeout_seconds,
            "timeout_configuration_error": timeout_error,
        },
    }
