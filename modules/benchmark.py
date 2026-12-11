"""Local benchmark storage and calculations for fictional purchase orders."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import math
from io import BytesIO
from pathlib import Path
import platform
import re
import sqlite3
import unicodedata
import uuid
from typing import Any, Generator, Mapping, Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from modules.ai_engine import OLLAMA_MODEL, inspect_model_loaded
from modules.database import get_database_path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_DIR = PROJECT_ROOT / "sample_data"
EXPECTED_PATH = SAMPLE_DIR / "expected_extractions.json"
BENCHMARK_OUTPUT_REQUIREMENTS_VERSION = "purchase-order-fields-v1"
_COMPARABLE_MEASUREMENT_SOURCES = {"app_timer", "locally_measured"}
_DURATION_COLUMNS = {
    "manual_entry_duration_seconds",
    "pdf_reading_duration_seconds",
    "ai_extraction_duration_seconds",
    "human_review_elapsed_duration_seconds",
    "correction_duration_seconds",
    "approval_duration_seconds",
    "excel_generation_duration_seconds",
    "total_end_to_end_duration_seconds",
}
_UPDATE_COLUMNS = _DURATION_COLUMNS | {
    "status",
    "measurement_source",
    "time_basis",
    "completed_at",
    "approval_timestamp",
    "expected_field_count",
    "raw_correct_field_count",
    "raw_incorrect_field_count",
    "raw_missing_field_count",
    "final_correct_field_count",
    "final_incorrect_field_count",
    "final_missing_field_count",
    "raw_exact_document_match",
    "final_exact_document_match",
    "raw_accuracy",
    "final_accuracy",
    "correction_count",
    "model_name",
    "model_loaded_before_run",
    "raw_extraction_json",
    "reviewed_data_json",
    "correction_history_json",
    "ollama_metrics_json",
    "failure_message",
}
_CURRENCY_CODES = {
    "$": "USD",
    "USD": "USD",
    "US DOLLAR": "USD",
    "€": "EUR",
    "EUR": "EUR",
    "EURO": "EUR",
    "£": "GBP",
    "GBP": "GBP",
    "POUND STERLING": "GBP",
    "₹": "INR",
    "INR": "INR",
    "INDIAN RUPEE": "INR",
}


class BenchmarkError(ValueError):
    """Raised for invalid or inconsistent benchmark operations."""


@dataclass(frozen=True)
class AccuracyResult:
    expected_field_count: int
    correct_field_count: int
    incorrect_field_count: int
    missing_field_count: int
    exact_document_match: bool

    @property
    def evaluated_field_count(self) -> int:
        return (
            self.correct_field_count
            + self.incorrect_field_count
            + self.missing_field_count
        )

    @property
    def accuracy(self) -> float | None:
        denominator = self.evaluated_field_count
        return self.correct_field_count / denominator if denominator else None


@dataclass(frozen=True)
class TimeSavings:
    saved_seconds: float
    saved_percent: float


@dataclass(frozen=True)
class BusinessImpact:
    daily_hours_saved: float
    monthly_hours_saved: float
    annual_hours_saved: float
    monthly_staff_time_value_inr: float


def load_expected_extractions() -> dict[str, dict[str, Any]]:
    try:
        payload = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BenchmarkError("Fictional benchmark expectations could not be loaded.") from exc
    if not isinstance(payload, dict):
        raise BenchmarkError("Fictional benchmark expectations are invalid.")
    return {
        name: record
        for name, record in payload.items()
        if not name.startswith("_") and isinstance(record, dict)
    }


def _validate_sample(sample_document_reference: str) -> None:
    if sample_document_reference not in load_expected_extractions():
        raise BenchmarkError("Choose one of the bundled fictional purchase orders.")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@contextmanager
def _database_connection(
    database_path: str | Path | None,
) -> Generator[sqlite3.Connection, None, None]:
    path = get_database_path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout = 15000")
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS benchmark_runs (
            run_id TEXT PRIMARY KEY,
            organization_id TEXT NOT NULL DEFAULT 'legacy-org',
            pair_id TEXT,
            sample_document_reference TEXT NOT NULL,
            processing_method TEXT NOT NULL
                CHECK(processing_method IN ('manual', 'ai_assisted')),
            status TEXT NOT NULL,
            measurement_source TEXT,
            time_basis TEXT,
            started_at TEXT NOT NULL,
            completed_at TEXT,
            approval_timestamp TEXT,
            manual_entry_duration_seconds REAL,
            pdf_reading_duration_seconds REAL,
            ai_extraction_duration_seconds REAL,
            human_review_elapsed_duration_seconds REAL,
            correction_duration_seconds REAL,
            approval_duration_seconds REAL,
            excel_generation_duration_seconds REAL,
            total_end_to_end_duration_seconds REAL,
            expected_field_count INTEGER,
            raw_correct_field_count INTEGER,
            raw_incorrect_field_count INTEGER,
            raw_missing_field_count INTEGER,
            final_correct_field_count INTEGER,
            final_incorrect_field_count INTEGER,
            final_missing_field_count INTEGER,
            raw_exact_document_match INTEGER,
            final_exact_document_match INTEGER,
            raw_accuracy REAL,
            final_accuracy REAL,
            correction_count INTEGER NOT NULL DEFAULT 0,
            model_name TEXT,
            model_loaded_before_run INTEGER,
            idle_time_included INTEGER NOT NULL DEFAULT 1,
            raw_extraction_json TEXT,
            reviewed_data_json TEXT,
            correction_history_json TEXT NOT NULL DEFAULT '[]',
            ollama_metrics_json TEXT,
            output_requirements_version TEXT,
            failure_message TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    existing_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(benchmark_runs)")
    }
    if "ollama_metrics_json" not in existing_columns:
        connection.execute("ALTER TABLE benchmark_runs ADD COLUMN ollama_metrics_json TEXT")
    if "output_requirements_version" not in existing_columns:
        connection.execute(
            "ALTER TABLE benchmark_runs ADD COLUMN output_requirements_version TEXT"
        )
    if "organization_id" not in existing_columns:
        connection.execute(
            "ALTER TABLE benchmark_runs ADD COLUMN organization_id TEXT NOT NULL DEFAULT 'legacy-org'"
        )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS benchmark_pairings (
            pair_id TEXT PRIMARY KEY,
            organization_id TEXT NOT NULL DEFAULT 'legacy-org',
            manual_run_id TEXT NOT NULL UNIQUE,
            ai_run_id TEXT NOT NULL UNIQUE,
            sample_document_reference TEXT NOT NULL,
            manual_measurement_source TEXT NOT NULL,
            ai_measurement_source TEXT NOT NULL,
            time_basis TEXT NOT NULL,
            manual_duration_seconds REAL NOT NULL,
            ai_duration_seconds REAL NOT NULL,
            output_requirements_version TEXT NOT NULL,
            output_requirements_confirmed INTEGER NOT NULL
                CHECK(output_requirements_confirmed = 1),
            confirmed_at TEXT NOT NULL
        )
        """
    )
    pairing_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(benchmark_pairings)")
    }
    if "organization_id" not in pairing_columns:
        connection.execute(
            "ALTER TABLE benchmark_pairings ADD COLUMN organization_id TEXT NOT NULL DEFAULT 'legacy-org'"
        )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS ix_benchmark_runs_pair ON benchmark_runs(pair_id)"
    )
    connection.execute(
        "CREATE INDEX IF NOT EXISTS ix_benchmark_runs_created ON benchmark_runs(created_at DESC)"
    )
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_benchmark_database(
    database_path: str | Path | None = None,
) -> None:
    with _database_connection(database_path):
        pass


def _decode_run(row: sqlite3.Row) -> dict[str, Any]:
    result = dict(row)
    for column in (
        "raw_extraction_json",
        "reviewed_data_json",
        "correction_history_json",
        "ollama_metrics_json",
    ):
        raw = result.pop(column, None)
        key = column.removesuffix("_json")
        try:
            result[key] = json.loads(raw) if raw is not None else ([] if key == "correction_history" else None)
        except json.JSONDecodeError:
            result[key] = [] if key == "correction_history" else None
    for column in (
        "raw_exact_document_match",
        "final_exact_document_match",
        "model_loaded_before_run",
        "idle_time_included",
    ):
        if result.get(column) is not None:
            result[column] = bool(result[column])
    return result


def _read_row(
    connection: sqlite3.Connection,
    run_id: str,
) -> dict[str, Any] | None:
    row = connection.execute(
        "SELECT * FROM benchmark_runs WHERE run_id = ?", (run_id,)
    ).fetchone()
    return _decode_run(row) if row is not None else None


def _insert_run(
    *,
    sample_document_reference: str,
    processing_method: str,
    status: str,
    pair_id: str | None,
    measurement_source: str | None,
    time_basis: str | None,
    organization_id: str,
    database_path: str | Path | None,
) -> dict[str, Any]:
    _validate_sample(sample_document_reference)
    if processing_method not in {"manual", "ai_assisted"}:
        raise BenchmarkError("The benchmark processing method is invalid.")
    now = _now()
    run_id = str(uuid.uuid4())
    with _database_connection(database_path) as connection:
        connection.execute(
            """
            INSERT INTO benchmark_runs (
                run_id, organization_id, pair_id, sample_document_reference, processing_method,
                status, measurement_source, time_basis, started_at, created_at, updated_at,
                output_requirements_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                organization_id,
                pair_id,
                sample_document_reference,
                processing_method,
                status,
                measurement_source,
                time_basis,
                now,
                now,
                now,
                BENCHMARK_OUTPUT_REQUIREMENTS_VERSION,
            ),
        )
        result = _read_row(connection, run_id)
    if result is None:
        raise BenchmarkError("The benchmark run could not be saved.")
    return result


def start_manual_run(
    sample_document_reference: str,
    *,
    organization_id: str = "legacy-org",
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    pair_id = str(uuid.uuid4())
    return _insert_run(
        sample_document_reference=sample_document_reference,
        processing_method="manual",
        status="in_progress",
        pair_id=pair_id,
        measurement_source="app_timer",
        time_basis="elapsed_wall_clock",
        organization_id=organization_id,
        database_path=database_path,
    )


def record_user_reported_manual_duration(
    sample_document_reference: str,
    duration_seconds: float,
    *,
    time_basis: str,
    organization_id: str = "legacy-org",
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    duration = _validated_duration(
        duration_seconds,
        "Manual duration",
        allow_zero=False,
    )
    if time_basis not in {"active_work", "elapsed_wall_clock"}:
        raise BenchmarkError("Choose whether the reported duration is active or elapsed time.")
    run = _insert_run(
        sample_document_reference=sample_document_reference,
        processing_method="manual",
        status="completed",
        pair_id=str(uuid.uuid4()),
        measurement_source="user_reported",
        time_basis=time_basis,
        organization_id=organization_id,
        database_path=database_path,
    )
    return update_benchmark_run(
        run["run_id"],
        {
            "manual_entry_duration_seconds": duration,
            "total_end_to_end_duration_seconds": duration,
            "completed_at": _now(),
        },
        organization_id=organization_id,
        database_path=database_path,
    )


def complete_manual_timer(
    run_id: str,
    duration_seconds: float,
    *,
    organization_id: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    duration = _validated_duration(duration_seconds, "Manual duration", allow_zero=False)
    run = get_benchmark_run(
        run_id,
        organization_id=organization_id,
        database_path=database_path,
    )
    if run is None or run["processing_method"] != "manual" or run["status"] != "in_progress":
        raise BenchmarkError("This manual benchmark timer is not active.")
    return update_benchmark_run(
        run_id,
        {
            "status": "completed",
            "manual_entry_duration_seconds": duration,
            "total_end_to_end_duration_seconds": duration,
            "completed_at": _now(),
        },
        organization_id=organization_id,
        database_path=database_path,
    )


def start_ai_run(
    sample_document_reference: str,
    *,
    paired_manual_run_id: str | None = None,
    organization_id: str = "legacy-org",
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    pair_id = None
    if paired_manual_run_id:
        manual = get_benchmark_run(
            paired_manual_run_id,
            organization_id=organization_id,
            database_path=database_path,
        )
        if (
            manual is None
            or manual["processing_method"] != "manual"
            or manual["status"] != "completed"
            or manual["sample_document_reference"] != sample_document_reference
        ):
            raise BenchmarkError("Choose a completed manual result for the same sample.")
        pair_id = manual["pair_id"]
    return _insert_run(
        sample_document_reference=sample_document_reference,
        processing_method="ai_assisted",
        status="awaiting_upload",
        pair_id=pair_id,
        measurement_source="app_timer",
        time_basis="elapsed_wall_clock",
        organization_id=organization_id,
        database_path=database_path,
    )


def begin_ai_processing(
    run_id: str,
    *,
    organization_id: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    """Atomically claim an uploaded AI run so a rerun cannot invoke it twice."""
    now = _now()
    with _database_connection(database_path) as connection:
        cursor = connection.execute(
            """
            UPDATE benchmark_runs
            SET status = 'processing', updated_at = ?
            WHERE run_id = ? AND processing_method = 'ai_assisted'
              AND status = 'awaiting_upload'
              AND (? IS NULL OR organization_id = ?)
            """,
            (now, run_id, organization_id, organization_id),
        )
        if cursor.rowcount != 1:
            raise BenchmarkError("This benchmark run is already processing or is no longer active.")
        result = _read_row(connection, run_id)
    if result is None:
        raise BenchmarkError("The benchmark run could not be loaded.")
    return result


def update_benchmark_run(
    run_id: str,
    changes: Mapping[str, Any],
    *,
    organization_id: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    if not changes:
        run = get_benchmark_run(
            run_id, organization_id=organization_id, database_path=database_path
        )
        if run is None:
            raise BenchmarkError("The benchmark run was not found.")
        return run
    invalid_columns = set(changes) - _UPDATE_COLUMNS
    if invalid_columns:
        raise BenchmarkError("The requested benchmark fields cannot be updated.")
    values = dict(changes)
    for column in _DURATION_COLUMNS.intersection(values):
        if values[column] is not None:
            values[column] = _validated_duration(
                values[column],
                column.replace("_", " "),
                allow_zero=True,
            )
    for column in (
        "expected_field_count",
        "raw_correct_field_count",
        "raw_incorrect_field_count",
        "raw_missing_field_count",
        "final_correct_field_count",
        "final_incorrect_field_count",
        "final_missing_field_count",
        "correction_count",
    ):
        if column in values and values[column] is not None:
            count = values[column]
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise BenchmarkError(f"{column.replace('_', ' ').capitalize()} must be a non-negative integer.")
    for column in ("raw_accuracy", "final_accuracy"):
        if column in values and values[column] is not None:
            number = _validated_number(values[column], column)
            if number < 0 or number > 1:
                raise BenchmarkError("Accuracy values must be between zero and one.")
            values[column] = number
    for column in (
        "raw_exact_document_match",
        "final_exact_document_match",
        "model_loaded_before_run",
    ):
        if column in values and values[column] is not None and not isinstance(values[column], bool):
            raise BenchmarkError(f"{column.replace('_', ' ').capitalize()} must be a boolean.")
    for column in (
        "raw_extraction_json",
        "reviewed_data_json",
        "correction_history_json",
        "ollama_metrics_json",
    ):
        if column in values and not isinstance(values[column], str):
            values[column] = json.dumps(values[column], ensure_ascii=False, separators=(",", ":"))
    if "completed_at" not in values:
        values["updated_at"] = _now()
    else:
        values["updated_at"] = _now()
    assignments = ", ".join(f"{column} = ?" for column in values)
    with _database_connection(database_path) as connection:
        cursor = connection.execute(
            f"UPDATE benchmark_runs SET {assignments} WHERE run_id = ?"
            + (" AND organization_id = ?" if organization_id is not None else ""),
            (*values.values(), run_id)
            + ((organization_id,) if organization_id is not None else ()),
        )
        if cursor.rowcount == 0:
            raise BenchmarkError("The benchmark run was not found.")
        result = _read_row(connection, run_id)
    if result is None:
        raise BenchmarkError("The updated benchmark run could not be loaded.")
    return result


def save_ai_extraction(
    run_id: str,
    extracted_data: Mapping[str, Any],
    *,
    initial_reviewed_data: Mapping[str, Any] | None = None,
    pdf_reading_duration_seconds: float,
    ai_extraction_duration_seconds: float,
    model_name: str,
    model_loaded_before_run: bool | None,
    organization_id: str | None = None,
    ollama_metrics: Mapping[str, Any] | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    run = get_benchmark_run(
        run_id,
        organization_id=organization_id,
        database_path=database_path,
    )
    if run is None or run["processing_method"] != "ai_assisted":
        raise BenchmarkError("The AI benchmark run was not found.")
    comparison = compare_sample_extraction(
        run["sample_document_reference"],
        extracted_data,
    )
    return update_benchmark_run(
        run_id,
        {
            "status": "review_required",
            "measurement_source": "locally_measured",
            "pdf_reading_duration_seconds": pdf_reading_duration_seconds,
            "ai_extraction_duration_seconds": ai_extraction_duration_seconds,
            "expected_field_count": comparison.expected_field_count,
            "raw_correct_field_count": comparison.correct_field_count,
            "raw_incorrect_field_count": comparison.incorrect_field_count,
            "raw_missing_field_count": comparison.missing_field_count,
            "raw_exact_document_match": comparison.exact_document_match,
            "raw_accuracy": comparison.accuracy,
            "model_name": model_name,
            "model_loaded_before_run": model_loaded_before_run,
            "ollama_metrics_json": dict(ollama_metrics or {}),
            "raw_extraction_json": dict(extracted_data),
            "reviewed_data_json": dict(initial_reviewed_data or extracted_data),
            "completed_at": None,
        },
        organization_id=organization_id,
        database_path=database_path,
    )


def save_ai_review(
    run_id: str,
    reviewed_data: Mapping[str, Any],
    corrections: Sequence[Mapping[str, Any]],
    *,
    organization_id: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    run = get_benchmark_run(
        run_id,
        organization_id=organization_id,
        database_path=database_path,
    )
    if run is None or run["status"] != "review_required":
        raise BenchmarkError("The benchmark review is not ready to save.")
    return update_benchmark_run(
        run_id,
        {
            "reviewed_data_json": dict(reviewed_data),
            "correction_history_json": list(corrections),
            "correction_count": len(
                {
                    (
                        item.get("field_name"),
                        item.get("line_number"),
                    )
                    for item in corrections
                    if isinstance(item, Mapping)
                }
            ),
        },
        organization_id=organization_id,
        database_path=database_path,
    )


def complete_ai_run(
    run_id: str,
    *,
    approval_timestamp: str,
    approval_duration_seconds: float,
    excel_generation_duration_seconds: float,
    organization_id: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    run = get_benchmark_run(
        run_id,
        organization_id=organization_id,
        database_path=database_path,
    )
    if (
        run is None
        or run["processing_method"] != "ai_assisted"
        or run["status"] != "review_required"
    ):
        raise BenchmarkError("The AI benchmark run is not ready to complete.")
    reviewed = run.get("reviewed_data")
    if not isinstance(reviewed, dict):
        raise BenchmarkError("The reviewed benchmark fields are unavailable.")
    comparison = compare_sample_extraction(
        run["sample_document_reference"],
        reviewed,
    )
    completed_at = _now()
    review_seconds = max(
        0.0,
        _timestamp_seconds(completed_at) - _timestamp_seconds(run["started_at"])
        - float(run.get("pdf_reading_duration_seconds") or 0)
        - float(run.get("ai_extraction_duration_seconds") or 0)
        - float(approval_duration_seconds)
        - float(excel_generation_duration_seconds),
    )
    total_seconds = max(
        0.0,
        _timestamp_seconds(completed_at) - _timestamp_seconds(run["started_at"]),
    )
    return update_benchmark_run(
        run_id,
        {
            "status": "completed",
            "completed_at": completed_at,
            "approval_timestamp": approval_timestamp,
            "human_review_elapsed_duration_seconds": review_seconds,
            "approval_duration_seconds": approval_duration_seconds,
            "excel_generation_duration_seconds": excel_generation_duration_seconds,
            "total_end_to_end_duration_seconds": total_seconds,
            "final_exact_document_match": comparison.exact_document_match,
            "final_accuracy": comparison.accuracy,
            "expected_field_count": comparison.expected_field_count,
            "final_correct_field_count": comparison.correct_field_count,
            "final_incorrect_field_count": comparison.incorrect_field_count,
            "final_missing_field_count": comparison.missing_field_count,
        },
        organization_id=organization_id,
        database_path=database_path,
    )


def fail_ai_run(
    run_id: str,
    message: str,
    *,
    organization_id: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    return update_benchmark_run(
        run_id,
        {
            "status": "failed",
            "failure_message": message[:300],
            "completed_at": _now(),
        },
        organization_id=organization_id,
        database_path=database_path,
    )


def get_benchmark_run(
    run_id: str,
    *,
    organization_id: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any] | None:
    with _database_connection(database_path) as connection:
        query = "SELECT * FROM benchmark_runs WHERE run_id = ?"
        parameters: tuple[Any, ...] = (run_id,)
        if organization_id is not None:
            query += " AND organization_id = ?"
            parameters += (organization_id,)
        row = connection.execute(query, parameters).fetchone()
        return _decode_run(row) if row is not None else None


def list_benchmark_runs(
    *,
    organization_id: str | None = None,
    database_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    with _database_connection(database_path) as connection:
        query = "SELECT * FROM benchmark_runs"
        parameters: tuple[Any, ...] = ()
        if organization_id is not None:
            query += " WHERE organization_id = ?"
            parameters = (organization_id,)
        query += " ORDER BY created_at DESC"
        rows = connection.execute(
            query, parameters
        ).fetchall()
    return [_decode_run(row) for row in rows]


def list_completed_manual_runs(
    sample_document_reference: str | None = None,
    *,
    database_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    runs = [
        run
        for run in list_benchmark_runs(database_path=database_path)
        if run["processing_method"] == "manual" and run["status"] == "completed"
    ]
    if sample_document_reference is not None:
        runs = [
            run
            for run in runs
            if run["sample_document_reference"] == sample_document_reference
        ]
    paired_ids = {
        run["pair_id"]
        for run in list_benchmark_runs(database_path=database_path)
        if run["processing_method"] == "ai_assisted"
        and run["pair_id"]
        and run["status"] in {"awaiting_upload", "processing", "review_required", "completed"}
    }
    return [run for run in runs if run["pair_id"] not in paired_ids]


def list_pairable_benchmark_runs(
    processing_method: str,
    *,
    database_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    if processing_method not in {"manual", "ai_assisted"}:
        raise BenchmarkError("Choose manual or AI-assisted benchmark runs.")
    runs = list_benchmark_runs(database_path=database_path)
    already_paired = {
        run_id
        for pair in calculate_paired_results(runs)
        for run_id in (str(pair["manual_run_id"]), str(pair["ai_run_id"]))
    }
    with _database_connection(database_path) as connection:
        audited = {
            run_id
            for row in connection.execute(
                "SELECT manual_run_id, ai_run_id FROM benchmark_pairings"
            )
            for run_id in (str(row["manual_run_id"]), str(row["ai_run_id"]))
        }

    def has_duration(run: Mapping[str, Any]) -> bool:
        duration_field = (
            "manual_entry_duration_seconds"
            if processing_method == "manual"
            else "total_end_to_end_duration_seconds"
        )
        return run.get(duration_field) is not None

    return [
        run
        for run in runs
        if run.get("processing_method") == processing_method
        and run.get("status") == "completed"
        and has_duration(run)
        and str(run["run_id"]) not in already_paired
        and str(run["run_id"]) not in audited
    ]


def validate_existing_pair(
    manual_run: Mapping[str, Any],
    ai_run: Mapping[str, Any],
) -> list[str]:
    issues: list[str] = []
    if manual_run.get("processing_method") != "manual":
        issues.append("Select a manual benchmark run.")
    if ai_run.get("processing_method") != "ai_assisted":
        issues.append("Select an AI-assisted benchmark run.")
    if manual_run.get("status") != "completed":
        issues.append("The manual run must be completed.")
    if ai_run.get("status") != "completed":
        issues.append("The AI-assisted run must be completed and approved.")

    manual_sample = manual_run.get("sample_document_reference")
    ai_sample = ai_run.get("sample_document_reference")
    if not isinstance(manual_sample, str) or manual_sample != ai_sample:
        issues.append("Both runs must use the exact same sample document.")
    elif manual_sample not in load_expected_extractions():
        issues.append("The sample does not have a supported output specification.")
    else:
        expected = load_expected_extractions()[manual_sample]
        expected_count = compare_sample_extraction(manual_sample, expected).expected_field_count
        if ai_run.get("expected_field_count") != expected_count:
            issues.append(
                "The AI run does not record the expected output fields for this sample."
            )

    manual_basis = manual_run.get("time_basis")
    ai_basis = ai_run.get("time_basis")
    if manual_basis != ai_basis or manual_basis != "elapsed_wall_clock":
        issues.append(
            "Both runs must use comparable elapsed wall-clock timing."
        )
    if manual_run.get("measurement_source") not in {
        *_COMPARABLE_MEASUREMENT_SOURCES,
        "user_reported",
    }:
        issues.append("The manual timing source is not recognized.")
    if ai_run.get("measurement_source") not in {
        *_COMPARABLE_MEASUREMENT_SOURCES,
        "user_reported",
    }:
        issues.append("The AI timing source is not recognized.")

    manual_duration = manual_run.get("manual_entry_duration_seconds")
    ai_duration = ai_run.get("total_end_to_end_duration_seconds")
    if (
        isinstance(manual_duration, bool)
        or not isinstance(manual_duration, (int, float))
        or not math.isfinite(float(manual_duration))
        or manual_duration <= 0
    ):
        issues.append("The manual run has no valid recorded duration.")
    if (
        isinstance(ai_duration, bool)
        or not isinstance(ai_duration, (int, float))
        or not math.isfinite(float(ai_duration))
        or ai_duration <= 0
    ):
        issues.append("The AI run has no valid end-to-end duration.")

    manual_version = manual_run.get("output_requirements_version")
    ai_version = ai_run.get("output_requirements_version")
    if manual_version and ai_version and manual_version != ai_version:
        issues.append("The runs use different purchase-order output requirements.")
    return issues


def pair_existing_benchmark_runs(
    manual_run_id: str,
    ai_run_id: str,
    *,
    output_requirements_confirmed: bool,
    organization_id: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    if not isinstance(output_requirements_confirmed, bool):
        raise BenchmarkError("Explicit confirmation of matching output requirements is required.")
    if not output_requirements_confirmed:
        raise BenchmarkError("Confirm that both runs used the same purchase-order output requirements.")
    if not manual_run_id or not ai_run_id or manual_run_id == ai_run_id:
        raise BenchmarkError("Select two different benchmark runs.")

    pair_id = str(uuid.uuid4())
    confirmed_at = _now()
    with _database_connection(database_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        scope = " AND organization_id = ?" if organization_id is not None else ""
        scope_params = (organization_id,) if organization_id is not None else ()
        manual_row = connection.execute(
            "SELECT * FROM benchmark_runs WHERE run_id = ?" + scope,
            (manual_run_id,) + scope_params,
        ).fetchone()
        ai_row = connection.execute(
            "SELECT * FROM benchmark_runs WHERE run_id = ?" + scope,
            (ai_run_id,) + scope_params,
        ).fetchone()
        if manual_row is None or ai_row is None:
            raise BenchmarkError("One of the selected benchmark runs no longer exists.")
        manual = _decode_run(manual_row)
        ai = _decode_run(ai_row)
        if manual.get("organization_id") != ai.get("organization_id"):
            raise BenchmarkError("Benchmark runs from different organizations cannot be paired.")
        issues = validate_existing_pair(manual, ai)
        if issues:
            raise BenchmarkError(" ".join(issues))

        used = connection.execute(
            """
            SELECT 1 FROM benchmark_pairings
            WHERE manual_run_id IN (?, ?) OR ai_run_id IN (?, ?)
            LIMIT 1
            """,
            (manual_run_id, ai_run_id, manual_run_id, ai_run_id),
        ).fetchone()
        if used is not None:
            raise BenchmarkError("A selected run has already been paired.")

        rows = connection.execute("SELECT * FROM benchmark_runs").fetchall()
        paired_run_ids = {
            run_id
            for result in calculate_paired_results([_decode_run(row) for row in rows])
            for run_id in (str(result["manual_run_id"]), str(result["ai_run_id"]))
        }
        if manual_run_id in paired_run_ids or ai_run_id in paired_run_ids:
            raise BenchmarkError("A selected run already belongs to a completed pair.")

        cursor = connection.execute(
            """
            UPDATE benchmark_runs
            SET pair_id = ?
            WHERE (run_id = ? AND processing_method = 'manual' AND status = 'completed')
               OR (run_id = ? AND processing_method = 'ai_assisted' AND status = 'completed')
            """,
            (pair_id, manual_run_id, ai_run_id),
        )
        if cursor.rowcount != 2:
            raise BenchmarkError("The selected runs changed before pairing; refresh and try again.")
        connection.execute(
            """
            INSERT INTO benchmark_pairings (
                pair_id, organization_id, manual_run_id, ai_run_id, sample_document_reference,
                manual_measurement_source, ai_measurement_source, time_basis,
                manual_duration_seconds, ai_duration_seconds,
                output_requirements_version, output_requirements_confirmed, confirmed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                pair_id,
                organization_id or str(manual["organization_id"]),
                manual_run_id,
                ai_run_id,
                str(manual["sample_document_reference"]),
                str(manual["measurement_source"]),
                str(ai["measurement_source"]),
                str(manual["time_basis"]),
                float(manual["manual_entry_duration_seconds"]),
                float(ai["total_end_to_end_duration_seconds"]),
                BENCHMARK_OUTPUT_REQUIREMENTS_VERSION,
                confirmed_at,
            ),
        )

    return {
        "pair_id": pair_id,
        "manual_run_id": manual_run_id,
        "ai_run_id": ai_run_id,
        "sample_document_reference": manual["sample_document_reference"],
        "manual_duration_seconds": manual["manual_entry_duration_seconds"],
        "ai_duration_seconds": ai["total_end_to_end_duration_seconds"],
        "confirmed_at": confirmed_at,
        "output_requirements_version": BENCHMARK_OUTPUT_REQUIREMENTS_VERSION,
    }


def list_benchmark_pairings(
    *,
    organization_id: str | None = None,
    database_path: str | Path | None = None,
) -> list[dict[str, Any]]:
    with _database_connection(database_path) as connection:
        query = "SELECT * FROM benchmark_pairings"
        parameters: tuple[Any, ...] = ()
        if organization_id is not None:
            query += " WHERE organization_id = ?"
            parameters = (organization_id,)
        rows = connection.execute(
            query + " ORDER BY confirmed_at", parameters
        ).fetchall()
    return [
        {
            **dict(row),
            "output_requirements_confirmed": bool(
                row["output_requirements_confirmed"]
            ),
        }
        for row in rows
    ]


def _flatten_fields(data: Mapping[str, Any]) -> dict[str, Any]:
    flattened: dict[str, Any] = {}
    for field, value in data.items():
        if field == "line_items" and isinstance(value, list):
            for index, item in enumerate(value):
                if isinstance(item, Mapping):
                    for item_field, item_value in item.items():
                        canonical_field = (
                            "product_name"
                            if item_field == "product_description"
                            else item_field
                        )
                        flattened[f"line_items[{index}].{canonical_field}"] = item_value
        else:
            flattened[field] = value
    return flattened


def _parse_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if not isinstance(value, str):
        return None
    source = value.strip()
    numeric = re.fullmatch(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", source)
    if numeric:
        first, second, year = (int(part) for part in numeric.groups())
        if first <= 12 and second <= 12 and first != second:
            return None
        month, day = (second, first) if first > 12 else (first, second)
        try:
            return date(year, month, day)
        except ValueError:
            return None
    for pattern in (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%d %B %Y",
        "%d %b %Y",
        "%B %d, %Y",
        "%b %d, %Y",
    ):
        try:
            return datetime.strptime(source, pattern).date()
        except ValueError:
            continue
    return None


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _values_equal(field: str, expected: object, actual: object) -> bool:
    if expected is None or actual is None:
        return expected is None and actual is None
    leaf = field.rsplit(".", 1)[-1]
    if leaf.endswith("_date"):
        expected_date = _parse_date(expected)
        actual_date = _parse_date(actual)
        if expected_date is not None and actual_date is not None:
            return expected_date == actual_date
    if leaf == "currency":
        expected_code = _CURRENCY_CODES.get(str(expected).strip().upper())
        actual_code = _CURRENCY_CODES.get(str(actual).strip().upper())
        if expected_code is not None and actual_code is not None:
            return expected_code == actual_code
    if leaf in {
        "quantity",
        "unit_price",
        "line_amount",
        "subtotal",
        "discount",
        "tax",
        "shipping_charges",
        "grand_total",
    }:
        expected_decimal = _decimal(expected)
        actual_decimal = _decimal(actual)
        if expected_decimal is not None and actual_decimal is not None:
            return expected_decimal == actual_decimal
    if leaf == "item_number":
        return str(expected).strip() == str(actual).strip()
    if isinstance(expected, str) and isinstance(actual, str):
        return (
            " ".join(unicodedata.normalize("NFC", expected).split())
            == " ".join(unicodedata.normalize("NFC", actual).split())
        )
    return expected == actual


def compare_sample_extraction(
    sample_document_reference: str,
    actual_data: Mapping[str, Any],
) -> AccuracyResult:
    _validate_sample(sample_document_reference)
    expected = load_expected_extractions()[sample_document_reference]
    expected_fields = _flatten_fields(expected)
    actual_fields = _flatten_fields(actual_data)
    correct = incorrect = missing = 0
    for field, expected_value in expected_fields.items():
        expected_is_missing = expected_value is None or (
            isinstance(expected_value, str) and not expected_value.strip()
        )
        actual_value = actual_fields.get(field)
        actual_is_missing = field not in actual_fields or actual_value is None or (
            isinstance(actual_value, str) and not actual_value.strip()
        )
        if expected_is_missing and actual_is_missing:
            correct += 1
        elif actual_is_missing:
            missing += 1
        elif _values_equal(field, expected_value, actual_value):
            correct += 1
        else:
            incorrect += 1
    unexpected_fields = set(actual_fields) - set(expected_fields)
    incorrect += len(unexpected_fields)
    return AccuracyResult(
        expected_field_count=len(expected_fields),
        correct_field_count=correct,
        incorrect_field_count=incorrect,
        missing_field_count=missing,
        exact_document_match=incorrect == 0 and missing == 0,
    )


def calculate_time_savings(
    manual_duration_seconds: float | None,
    ai_duration_seconds: float | None,
) -> TimeSavings | None:
    if manual_duration_seconds is None or ai_duration_seconds is None:
        return None
    manual = _validated_duration(manual_duration_seconds, "Manual duration", allow_zero=False)
    ai = _validated_duration(ai_duration_seconds, "AI-assisted duration", allow_zero=True)
    saved = manual - ai
    return TimeSavings(saved, saved / manual * 100)


def calculate_paired_results(
    runs: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    pairs: dict[str, dict[str, list[Mapping[str, Any]]]] = {}
    for run in sorted(runs, key=lambda item: str(item.get("created_at") or "")):
        pair_id = run.get("pair_id")
        if not pair_id or run.get("status") != "completed":
            continue
        method = run.get("processing_method")
        if method not in {"manual", "ai_assisted"}:
            continue
        pairs.setdefault(str(pair_id), {}).setdefault(str(method), []).append(run)

    results: list[dict[str, Any]] = []
    for pair_id, members in pairs.items():
        manual_runs = members.get("manual", [])
        ai_runs = members.get("ai_assisted", [])
        if len(manual_runs) != 1 or len(ai_runs) != 1:
            continue
        manual = manual_runs[0]
        ai = ai_runs[0]
        if validate_existing_pair(manual, ai):
            continue
        savings = calculate_time_savings(
            manual.get("manual_entry_duration_seconds"),
            ai.get("total_end_to_end_duration_seconds"),
        )
        if savings is None:
            continue
        results.append(
            {
                "pair_id": pair_id,
                "sample_document_reference": manual["sample_document_reference"],
                "manual_run_id": manual["run_id"],
                "ai_run_id": ai["run_id"],
                "manual_duration_seconds": manual["manual_entry_duration_seconds"],
                "ai_duration_seconds": ai["total_end_to_end_duration_seconds"],
                "saved_seconds": savings.saved_seconds,
                "saved_percent": savings.saved_percent,
            }
        )
    return sorted(results, key=lambda item: str(item["sample_document_reference"]))


def calculate_business_impact(
    average_saved_seconds: float,
    *,
    documents_per_day: float,
    working_days_per_month: int,
    employee_hourly_cost_inr: float,
) -> BusinessImpact:
    saved = _validated_number(average_saved_seconds, "Average time saved")
    daily_documents = _validated_number(documents_per_day, "Documents per day")
    hourly_cost = _validated_number(employee_hourly_cost_inr, "Hourly cost")
    if daily_documents < 0:
        raise BenchmarkError("Documents per day cannot be negative.")
    if hourly_cost < 0:
        raise BenchmarkError("Hourly employee cost cannot be negative.")
    if (
        isinstance(working_days_per_month, bool)
        or not isinstance(working_days_per_month, int)
        or not 0 <= working_days_per_month <= 31
    ):
        raise BenchmarkError("Working days per month must be between 0 and 31.")
    daily_hours = saved * daily_documents / 3600
    monthly_hours = daily_hours * working_days_per_month
    return BusinessImpact(
        daily_hours_saved=daily_hours,
        monthly_hours_saved=monthly_hours,
        annual_hours_saved=monthly_hours * 12,
        monthly_staff_time_value_inr=monthly_hours * hourly_cost,
    )


def summarize_benchmarks(
    runs: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    completed = [run for run in runs if run.get("status") == "completed"]
    manual = [
        run for run in completed
        if run.get("processing_method") == "manual"
        and run.get("manual_entry_duration_seconds") is not None
    ]
    ai = [
        run for run in completed
        if run.get("processing_method") == "ai_assisted"
        and run.get("total_end_to_end_duration_seconds") is not None
    ]
    pairs = calculate_paired_results(runs)
    savings = [item["saved_seconds"] for item in pairs]
    raw_runs = [
        run
        for run in runs
        if run.get("processing_method") == "ai_assisted"
        and run.get("raw_extraction") is not None
        and run.get("status") in {"review_required", "completed"}
    ]
    raw_denominator = sum(
        int(run.get("raw_correct_field_count") or 0)
        + int(run.get("raw_incorrect_field_count") or 0)
        + int(run.get("raw_missing_field_count") or 0)
        for run in raw_runs
    )
    raw_correct = sum(
        int(run.get("raw_correct_field_count") or 0)
        for run in raw_runs
    )
    final_runs = [
        run for run in completed
        if run.get("processing_method") == "ai_assisted"
        and run.get("final_accuracy") is not None
    ]
    final_denominator = sum(
        int(run.get("final_correct_field_count") or 0)
        + int(run.get("final_incorrect_field_count") or 0)
        + int(run.get("final_missing_field_count") or 0)
        for run in final_runs
    )
    final_correct = sum(
        int(run.get("final_correct_field_count") or 0)
        for run in final_runs
    )
    raw_samples = {
        str(run["sample_document_reference"])
        for run in raw_runs
        if run.get("sample_document_reference")
    }
    failed_ai_runs = [
        run
        for run in runs
        if run.get("processing_method") == "ai_assisted"
        and run.get("status") == "failed"
    ]
    incomplete_ai_runs = [
        run
        for run in runs
        if run.get("processing_method") == "ai_assisted"
        and run.get("status") in {"awaiting_upload", "processing", "review_required"}
    ]
    return {
        "manual_run_count": len(manual),
        "ai_run_count": len(ai),
        "paired_run_count": len(pairs),
        "raw_extraction_attempt_count": len(raw_runs),
        "raw_accuracy_run_count": len(raw_runs),
        "raw_accuracy_sample_count": len(raw_samples),
        "repeated_raw_extraction_attempt_count": max(0, len(raw_runs) - len(raw_samples)),
        "failed_ai_attempt_count": len(failed_ai_runs),
        "incomplete_ai_run_count": len(incomplete_ai_runs),
        "average_manual_seconds": (
            sum(float(run["manual_entry_duration_seconds"]) for run in manual) / len(manual)
            if manual else None
        ),
        "average_ai_end_to_end_seconds": (
            sum(float(run["total_end_to_end_duration_seconds"]) for run in ai) / len(ai)
            if ai else None
        ),
        "average_time_saved_seconds": sum(savings) / len(savings) if savings else None,
        "average_time_saved_percent": (
            sum(float(item["saved_percent"]) for item in pairs) / len(pairs)
            if pairs else None
        ),
        "raw_accuracy": raw_correct / raw_denominator if raw_denominator else None,
        "raw_accuracy_denominator": raw_denominator,
        "final_accuracy": (
            final_correct / final_denominator if final_denominator else None
        ),
        "final_accuracy_denominator": final_denominator,
        "final_accuracy_run_count": len(final_runs),
        "documents_requiring_corrections": sum(
            1 for run in ai if int(run.get("correction_count") or 0) > 0
        ),
    }


def create_benchmark_report_workbook(
    runs: Sequence[Mapping[str, Any]],
    *,
    hardware_description: str = "",
    pairings: Sequence[Mapping[str, Any]] = (),
) -> bytes:
    """Export benchmark runs, paired comparisons, and the test methodology."""
    completed_ai = [
        run
        for run in runs
        if run.get("processing_method") == "ai_assisted"
        and run.get("status") == "completed"
    ]
    pairs = calculate_paired_results(runs)
    workbook = Workbook()
    run_sheet = workbook.active
    run_sheet.title = "Benchmark Runs"
    run_sheet.append(
        (
            "Run ID",
            "Pair ID",
            "Sample document",
            "Method",
            "Status",
            "Measurement source",
            "Time basis",
            "Manual entry seconds",
            "PDF reading seconds",
            "AI extraction seconds",
            "Human review elapsed seconds",
            "Correction seconds",
            "Approval action seconds",
            "Excel generation seconds",
            "End-to-end seconds",
            "Expected fields",
            "Raw correct fields",
            "Raw incorrect fields",
            "Raw missing fields",
            "Final correct fields",
            "Final incorrect fields",
            "Final missing fields",
            "Raw accuracy percent",
            "Final accuracy percent",
            "Correction count",
            "Raw exact match",
            "Final exact match",
            "Model",
            "Model loaded before run",
            "Output requirements version",
            "Model load seconds",
            "Prompt evaluation seconds",
            "Token generation seconds",
            "Ollama request seconds",
            "Extraction wall-clock seconds",
            "Lock wait seconds",
            "Prompt tokens",
            "Generated tokens",
            "Created at (UTC)",
        )
    )
    duration_fields = (
        "manual_entry_duration_seconds",
        "pdf_reading_duration_seconds",
        "ai_extraction_duration_seconds",
        "human_review_elapsed_duration_seconds",
        "correction_duration_seconds",
        "approval_duration_seconds",
        "excel_generation_duration_seconds",
        "total_end_to_end_duration_seconds",
    )
    for run in runs:
        ollama_metrics = run.get("ollama_metrics")
        if not isinstance(ollama_metrics, Mapping):
            ollama_metrics = {}
        run_sheet.append(
            [
                run.get("run_id"),
                run.get("pair_id"),
                run.get("sample_document_reference"),
                run.get("processing_method"),
                run.get("status"),
                run.get("measurement_source"),
                run.get("time_basis"),
                *[run.get(field) for field in duration_fields],
                run.get("expected_field_count"),
                run.get("raw_correct_field_count"),
                run.get("raw_incorrect_field_count"),
                run.get("raw_missing_field_count"),
                run.get("final_correct_field_count"),
                run.get("final_incorrect_field_count"),
                run.get("final_missing_field_count"),
                _percent(run.get("raw_accuracy")),
                _percent(run.get("final_accuracy")),
                run.get("correction_count"),
                run.get("raw_exact_document_match"),
                run.get("final_exact_document_match"),
                run.get("model_name"),
                (
                    "Yes"
                    if run.get("model_loaded_before_run") is True
                    else "No"
                    if run.get("model_loaded_before_run") is False
                    else "Not recorded"
                ),
                run.get("output_requirements_version"),
                ollama_metrics.get("model_load_seconds"),
                ollama_metrics.get("prompt_evaluation_seconds"),
                ollama_metrics.get("token_generation_seconds"),
                ollama_metrics.get("request_elapsed_seconds"),
                ollama_metrics.get("wall_clock_seconds"),
                ollama_metrics.get("lock_wait_seconds"),
                ollama_metrics.get("prompt_tokens"),
                ollama_metrics.get("generated_tokens"),
                run.get("created_at"),
            ]
        )

    paired_sheet = workbook.create_sheet("Paired Results")
    paired_sheet.append(
        (
            "Sample document",
            "Manual duration seconds",
            "AI end-to-end seconds",
            "Time saved seconds",
            "Time saved percent",
            "Raw AI accuracy percent",
            "Final approved accuracy percent",
        )
    )
    runs_by_id = {str(run.get("run_id")): run for run in runs}
    for pair in pairs:
        ai_run = runs_by_id[str(pair["ai_run_id"])]
        paired_sheet.append(
            [
                pair["sample_document_reference"],
                pair["manual_duration_seconds"],
                pair["ai_duration_seconds"],
                pair["saved_seconds"],
                pair["saved_percent"],
                _percent(ai_run.get("raw_accuracy")),
                _percent(ai_run.get("final_accuracy")),
            ]
        )

    if pairings:
        audit_sheet = workbook.create_sheet("Pairing Audit")
        audit_sheet.append(
            (
                "Pair ID",
                "Manual run ID",
                "AI run ID",
                "Sample document",
                "Manual measurement source",
                "AI measurement source",
                "Time basis",
                "Manual seconds",
                "AI end-to-end seconds",
                "Output requirements version",
                "Output requirements confirmed",
                "Confirmed at (UTC)",
            )
        )
        for pairing in pairings:
            audit_sheet.append(
                [
                    pairing.get("pair_id"),
                    pairing.get("manual_run_id"),
                    pairing.get("ai_run_id"),
                    pairing.get("sample_document_reference"),
                    pairing.get("manual_measurement_source"),
                    pairing.get("ai_measurement_source"),
                    pairing.get("time_basis"),
                    pairing.get("manual_duration_seconds"),
                    pairing.get("ai_duration_seconds"),
                    pairing.get("output_requirements_version"),
                    pairing.get("output_requirements_confirmed"),
                    pairing.get("confirmed_at"),
                ]
            )

    methodology = workbook.create_sheet("Methodology")
    methodology.append(("Item", "Description"))
    unique_samples = {
        str(run["sample_document_reference"])
        for run in completed_ai
    }
    summary = summarize_benchmarks(runs)
    method_rows = (
        ("Report generated at (UTC)", _now()),
        ("Test sample size", str(len(unique_samples))),
        ("Completed AI-assisted runs", str(len(completed_ai))),
        ("Model", OLLAMA_MODEL),
        ("Hardware configuration", hardware_description.strip() or "Not recorded"),
        ("Operating system", platform.platform()),
        ("Processor", platform.processor() or "Not reported by Python"),
        (
            "Timing scope",
            "AI end-to-end time starts when the fictional PDF is uploaded and ends after "
            "approval and Excel generation. Review is elapsed wall-clock time and includes "
            "time away; active employee time is not inferred.",
        ),
        (
            "Manual timing",
            "App timers are elapsed wall-clock measures; externally entered values are "
            "user-reported and retain their declared time basis.",
        ),
        (
            "Time saved",
            "Manual duration minus paired AI-assisted end-to-end duration. Savings may be negative.",
        ),
        (
            "Raw extraction accuracy",
            "Correct raw fields divided by correct + incorrect + missing evaluated fields. "
            "An absent expected-null optional field counts as correct; unexpected output fields count as incorrect.",
        ),
        (
            "Final accuracy",
            "The same comparison after human review and approval; reported separately from raw AI accuracy.",
        ),
        (
            "Raw extraction accuracy population",
            f"{summary['raw_extraction_attempt_count']} saved extraction outputs across "
            f"{summary['raw_accuracy_sample_count']} distinct samples and "
            f"{summary['raw_accuracy_denominator']} evaluated fields. Includes completed "
            "and review-required outputs; failed attempts without a saved extraction are excluded. "
            f"Repeated extraction attempts: {summary['repeated_raw_extraction_attempt_count']}.",
        ),
        (
            "Final approved accuracy population",
            f"{summary['final_accuracy_run_count']} completed AI-assisted runs with a final "
            f"accuracy result across {summary['final_accuracy_denominator']} evaluated fields.",
        ),
        (
            "Failed and incomplete attempts",
            f"Failed AI attempts: {summary['failed_ai_attempt_count']}; incomplete AI runs: "
            f"{summary['incomplete_ai_run_count']}. Failed attempts do not contribute to accuracy.",
        ),
        (
            "Legacy pair confirmation",
            "Pairing existing runs requires an explicit confirmation that output requirements and "
            "elapsed wall-clock task scope were equivalent. The Pairing Audit sheet records that confirmation.",
        ),
        (
            "Comparison policy",
            "Whitespace is collapsed and Unicode is normalized; text and product order remain case-sensitive. "
            "Decimals compare numerically. Unambiguous dates normalize; ambiguous numeric dates do not.",
        ),
        (
            "Scope and limitations",
            "Only bundled fictional purchase orders are accepted. Results from these samples are not "
            "production-wide accuracy or guaranteed savings. No external service or cloud AI is used.",
        ),
    )
    for row in method_rows:
        methodology.append(row)

    for sheet in workbook.worksheets:
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        sheet.sheet_view.showGridLines = False
        for cell in sheet[1]:
            cell.fill = PatternFill("solid", fgColor="16233F")
            cell.font = Font(name="Aptos", size=10, bold=True, color="FFFFFF")
            cell.alignment = Alignment(wrap_text=True, vertical="center")
        for column_cells in sheet.columns:
            column_index = column_cells[0].column
            width = min(
                max(max(len(str(cell.value or "")) for cell in column_cells) + 2, 12),
                64,
            )
            sheet.column_dimensions[get_column_letter(column_index)].width = width
    workbook.properties.title = "DocuFlow AI benchmark report"
    workbook.properties.creator = "DocuFlow AI"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _percent(value: object) -> float | None:
    return round(float(value) * 100, 2) if isinstance(value, (int, float)) else None


def _validated_number(value: object, label: str) -> float:
    if isinstance(value, bool):
        raise BenchmarkError(f"{label} must be a finite number.")
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise BenchmarkError(f"{label} must be a finite number.") from exc
    if not math.isfinite(parsed):
        raise BenchmarkError(f"{label} must be a finite number.")
    return parsed


def _validated_duration(value: object, label: str, *, allow_zero: bool) -> float:
    parsed = _validated_number(value, label)
    if parsed < 0 or (not allow_zero and parsed == 0):
        qualifier = "zero or greater" if allow_zero else "greater than zero"
        raise BenchmarkError(f"{label} must be {qualifier}.")
    return parsed


def _timestamp_seconds(value: str) -> float:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise BenchmarkError("A benchmark timestamp is invalid.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()
