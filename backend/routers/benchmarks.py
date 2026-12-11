from __future__ import annotations

from typing import Any
import platform

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from backend.config import SAMPLE_DATA_DIR
from backend.schemas.benchmarks import (
    AIBenchmarkRequest,
    ManualBenchmarkRequest,
    PairBenchmarkRequest,
    ProjectionRequest,
)
from backend.security import audit, get_current_user
from modules.ai_engine import OLLAMA_MODEL, inspect_model_loaded
from modules.benchmark import (
    calculate_business_impact,
    calculate_paired_results,
    complete_ai_run,
    complete_manual_timer,
    create_benchmark_report_workbook,
    get_benchmark_run,
    list_benchmark_pairings,
    list_benchmark_runs,
    load_expected_extractions,
    pair_existing_benchmark_runs,
    record_user_reported_manual_duration,
    start_ai_run,
    start_manual_run,
    summarize_benchmarks,
    update_benchmark_run,
)
from modules.database import get_document

router = APIRouter(
    prefix="/benchmarks",
    tags=["benchmarks"],
    dependencies=[Depends(get_current_user)],
)


def _scope(request: Request) -> tuple[dict[str, Any], str | None]:
    user = request.state.user
    if user["role"] in {"admin", "super_admin"}:
        organization_id = None
        audit(user, "view_global_benchmarks", "benchmark", None)
    elif user["role"] in {"client", "organization_admin"}:
        organization_id = str(user["organization_id"])
    else:
        # Benchmark runs predate employee attribution; do not expose another
        # employee's organization-wide measurements as personal analytics.
        organization_id = ""
    return user, organization_id


def _client_organization(user: dict[str, Any]) -> str:
    if user["role"] != "client" or not user["organization_id"]:
        raise HTTPException(
            status_code=403,
            detail={"code": "client_role_required", "message": "A client organization is required for this benchmark action."},
        )
    return str(user["organization_id"])


@router.get("/summary")
def benchmark_summary(request: Request) -> dict[str, Any]:
    _, organization_id = _scope(request)
    runs = list_benchmark_runs(organization_id=organization_id)
    return {
        "data": {
            **summarize_benchmarks(runs),
            "pairs": calculate_paired_results(runs),
            "pairings": list_benchmark_pairings(organization_id=organization_id),
        }
    }


@router.get("/samples")
def benchmark_samples(request: Request) -> dict[str, Any]:
    _scope(request)
    samples = load_expected_extractions()
    return {
        "data": [
            {
                "sample_document_reference": name,
                "pdf_available": (SAMPLE_DATA_DIR / name).is_file(),
            }
            for name in sorted(samples)
        ]
    }


@router.get("/runs")
def benchmark_runs(request: Request) -> dict[str, Any]:
    _, organization_id = _scope(request)
    return {"data": list_benchmark_runs(organization_id=organization_id)}


@router.post("/manual")
def manual_benchmark(request: ManualBenchmarkRequest, http_request: Request) -> dict[str, Any]:
    user, _ = _scope(http_request)
    organization_id = _client_organization(user)
    if request.action == "start":
        run = start_manual_run(
            request.sample_document_reference,
            organization_id=organization_id,
        )
    elif request.action == "record":
        if request.duration_seconds is None:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "duration_required",
                    "message": "Enter the measured manual duration.",
                },
            )
        run = record_user_reported_manual_duration(
            request.sample_document_reference,
            request.duration_seconds,
            time_basis=request.time_basis,
            organization_id=organization_id,
        )
    else:
        if request.run_id is None or request.duration_seconds is None:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "timer_details_required",
                    "message": "An active run ID and measured duration are required.",
                },
            )
        run = complete_manual_timer(
            request.run_id,
            request.duration_seconds,
            organization_id=organization_id,
        )
    return {"data": run}


@router.post("/ai")
def ai_benchmark(request: AIBenchmarkRequest, http_request: Request) -> dict[str, Any]:
    user, _ = _scope(http_request)
    organization_id = _client_organization(user)
    if request.action == "start":
        sample = request.sample_document_reference
        if not sample or sample not in load_expected_extractions():
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "unsupported_benchmark_sample",
                    "message": "Choose a bundled fictional purchase-order sample.",
                },
            )
        run = start_ai_run(
            sample,
            paired_manual_run_id=request.paired_manual_run_id,
            organization_id=organization_id,
        )
        run = update_benchmark_run(
            str(run["run_id"]),
            {"model_loaded_before_run": inspect_model_loaded(OLLAMA_MODEL)},
            organization_id=organization_id,
        )
        return {
            "data": {
                **run,
                "next_step": (
                    "Upload the matching fictional sample to the document upload endpoint "
                    "with this benchmark_run_id, then process, review, approve, and export it."
                ),
            }
        }

    if not request.run_id or not request.document_id:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "benchmark_completion_details_required",
                "message": "A benchmark run ID and processed document ID are required.",
            },
        )
    run = get_benchmark_run(request.run_id, organization_id=organization_id)
    document = get_document(request.document_id, organization_id=organization_id)
    if run is None or document is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "benchmark_or_document_not_found",
                "message": "The benchmark run or linked document was not found.",
            },
        )
    metrics = run.get("ollama_metrics")
    if not isinstance(metrics, dict) or metrics.get("api_document_id") != request.document_id:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "benchmark_document_mismatch",
                "message": "This document was not processed by the selected benchmark run.",
            },
        )
    if run.get("status") == "completed":
        return {"data": run}
    activities = document.get("activities", [])
    exported = any(item.get("event_type") == "excel_generated" for item in activities)
    if document.get("status") != "Approved" or not exported:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "benchmark_workflow_incomplete",
                "message": "Approve the document and generate its Excel export before completing the benchmark.",
            },
        )
    if run.get("approval_duration_seconds") is None or not run.get("approval_timestamp"):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "benchmark_timing_incomplete",
                "message": "The API did not record the approval timing for this benchmark.",
            },
        )
    completed = complete_ai_run(
        request.run_id,
        approval_timestamp=str(run["approval_timestamp"]),
        approval_duration_seconds=float(run["approval_duration_seconds"]),
        excel_generation_duration_seconds=float(
            run.get("excel_generation_duration_seconds") or 0
        ),
        organization_id=organization_id,
    )
    return {"data": completed}


@router.post("/pair")
def pair_benchmarks(request: PairBenchmarkRequest, http_request: Request) -> dict[str, Any]:
    user, _ = _scope(http_request)
    organization_id = _client_organization(user)
    pair = pair_existing_benchmark_runs(
        request.manual_run_id,
        request.ai_run_id,
        output_requirements_confirmed=request.output_requirements_confirmed,
        organization_id=organization_id,
    )
    return {"data": pair}


@router.get("/report")
def benchmark_report(request: Request) -> Response:
    _, organization_id = _scope(request)
    workbook = create_benchmark_report_workbook(
        list_benchmark_runs(organization_id=organization_id),
        hardware_description=platform.processor() or platform.machine(),
        pairings=list_benchmark_pairings(organization_id=organization_id),
    )
    return Response(
        content=workbook,
        media_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        headers={
            "Content-Disposition": 'attachment; filename="docuflow-benchmark-report.xlsx"'
        },
    )


@router.post("/projection")
def benchmark_projection(
    request: ProjectionRequest,
    http_request: Request,
) -> dict[str, Any]:
    _, organization_id = _scope(http_request)
    summary = summarize_benchmarks(
        list_benchmark_runs(organization_id=organization_id)
    )
    average_saved = summary.get("average_time_saved_seconds")
    pair_count = int(summary.get("paired_run_count") or 0)
    if average_saved is None or pair_count == 0:
        return {
            "data": {
                "available": False,
                "reason": "A valid completed benchmark pair is required.",
                "paired_run_count": pair_count,
                "projection": None,
            }
        }
    impact = calculate_business_impact(
        float(average_saved),
        documents_per_day=request.documents_per_day,
        working_days_per_month=request.working_days_per_month,
        employee_hourly_cost_inr=request.employee_hourly_cost_inr,
    )
    return {
        "data": {
            "available": True,
            "basis": "measured average time saved across valid paired runs",
            "paired_run_count": pair_count,
            "average_time_saved_seconds": average_saved,
            "assumptions": request.model_dump(),
            "projection": impact.__dict__,
        }
    }
