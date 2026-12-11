from __future__ import annotations

from pathlib import Path
import os
import re

APP_TITLE = "DocuFlow AI API"
API_VERSION = "1.0.0"
API_PREFIX = "/api/v1"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_STAGED_UPLOAD_BYTES = 60 * 1024 * 1024
STAGED_UPLOAD_TTL_SECONDS = 30 * 60
MIN_INFERENCE_MEMORY_BYTES = 1536 * 1024 * 1024
PROJECT_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_DATA_DIR = PROJECT_ROOT / "sample_data"
_LOCAL_ENV_KEYS = {
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "GEMINI_BACKUP_ENABLED",
    "LOCAL_AI_TIMEOUT_SECONDS",
}


def local_environment_path() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "DocuFlowAI" / ".env"
    return PROJECT_ROOT / ".env"


def load_local_environment(path: str | Path | None = None) -> None:
    """Load optional AI settings from a local, non-repository environment file."""
    env_path = Path(path) if path is not None else local_environment_path()
    try:
        lines = env_path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return
    except OSError as exc:
        raise RuntimeError("Could not read the local environment file.") from exc

    for line_number, line in enumerate(lines, start=1):
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        name, separator, raw_value = entry.partition("=")
        name = name.strip()
        if (
            not separator
            or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) is None
        ):
            raise ValueError(
                f"Invalid local environment entry on line {line_number}."
            )
        if name not in _LOCAL_ENV_KEYS:
            continue

        value = raw_value.strip()
        if value.startswith(("'", '"')):
            quote = value[0]
            if len(value) < 2 or value[-1] != quote:
                raise ValueError(
                    f"Invalid quoted local environment value on line {line_number}."
                )
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", maxsplit=1)[0].rstrip()
        if not os.environ.get(name, "").strip():
            os.environ[name] = value


load_local_environment()

_DEFAULT_CORS_ORIGINS = (
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "http://127.0.0.1:4173",
    "http://localhost:4173",
)
CORS_ORIGINS = tuple(
    origin.strip()
    for origin in os.getenv(
        "DOCUFLOW_CORS_ORIGINS",
        ",".join(_DEFAULT_CORS_ORIGINS),
    ).split(",")
    if origin.strip()
)


def local_data_directory() -> Path:
    from modules.database import get_database_path

    return get_database_path().parent
