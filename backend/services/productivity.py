from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from modules.benchmark import (
    calculate_paired_results,
    list_benchmark_pairings,
    list_benchmark_runs,
)
from modules.database import get_productivity_records

IST = timezone(timedelta(hours=5, minutes=30), name="IST")
_UTC = timezone.utc
_TREND_WEEKS = 12


def _as_ist(value: str) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_UTC)
    return parsed.astimezone(IST)


def resolve_productivity_range(
    period: str,
    *,
    date_from: str | None = None,
    date_to: str | None = None,
    now: datetime | None = None,
) -> tuple[date, date]:
    today = (now or datetime.now(IST)).astimezone(IST).date()
    current_week_start = today - timedelta(days=today.weekday())
    if period == "current_week":
        return current_week_start, current_week_start + timedelta(days=6)
    if period == "previous_week":
        previous_week_start = current_week_start - timedelta(days=7)
        return previous_week_start, previous_week_start + timedelta(days=6)
    if period != "custom":
        raise ValueError("Choose the current week, previous week, or a custom date range.")
    if not date_from or not date_to:
        raise ValueError("Both dates are required for a custom range.")
    try:
        start = date.fromisoformat(date_from)
        end = date.fromisoformat(date_to)
    except ValueError as exc:
        raise ValueError("Enter valid dates in YYYY-MM-DD format.") from exc
    if start > end:
        raise ValueError("The start date must not be after the end date.")
    return start, end


def _completed_pairs(
    runs: Sequence[Mapping[str, Any]],
    pairings: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    pairing_by_id = {
        str(pairing["pair_id"]): pairing
        for pairing in pairings
        if pairing.get("pair_id") and pairing.get("output_requirements_confirmed")
    }
    runs_by_id = {str(run["run_id"]): run for run in runs if run.get("run_id")}
    valid_results = calculate_paired_results(runs)
    accepted: list[dict[str, Any]] = []
    seen_pair_ids: set[str] = set()
    seen_run_ids: set[str] = set()
    for result in valid_results:
        pair_id = str(result["pair_id"])
        pairing = pairing_by_id.get(pair_id)
        manual_id = str(result["manual_run_id"])
        ai_id = str(result["ai_run_id"])
        manual = runs_by_id.get(manual_id)
        ai = runs_by_id.get(ai_id)
        if (
            pairing is None
            or pair_id in seen_pair_ids
            or manual_id in seen_run_ids
            or ai_id in seen_run_ids
            or manual is None
            or ai is None
            or str(pairing.get("manual_run_id")) != manual_id
            or str(pairing.get("ai_run_id")) != ai_id
            or manual.get("organization_id") != ai.get("organization_id")
            or pairing.get("organization_id") != manual.get("organization_id")
        ):
            continue
        completed_at = _as_ist(str(ai.get("completed_at") or ""))
        if completed_at is None:
            continue
        accepted.append(
            {
                **result,
                "completed_at_ist": completed_at,
                "saved_seconds": float(result["saved_seconds"]),
                "manual_duration_seconds": float(result["manual_duration_seconds"]),
                "ai_duration_seconds": float(result["ai_duration_seconds"]),
            }
        )
        seen_pair_ids.add(pair_id)
        seen_run_ids.update((manual_id, ai_id))
    return accepted


def _date_range(date_from: date, date_to: date):
    day = date_from
    while day <= date_to:
        yield day
        day += timedelta(days=1)


def build_weekly_productivity_report(
    *,
    documents: Sequence[Mapping[str, Any]],
    approval_events: Sequence[Mapping[str, Any]],
    runs: Sequence[Mapping[str, Any]],
    pairings: Sequence[Mapping[str, Any]],
    date_from: date,
    date_to: date,
    now: datetime | None = None,
) -> dict[str, Any]:
    if date_from > date_to:
        raise ValueError("The start date must not be after the end date.")

    pairs = _completed_pairs(runs, pairings)
    period_pairs = [
        pair
        for pair in pairs
        if date_from <= pair["completed_at_ist"].date() <= date_to
    ]
    measured_available = bool(period_pairs)
    measured_manual_seconds = (
        sum(pair["manual_duration_seconds"] for pair in period_pairs)
        if measured_available
        else None
    )
    measured_ai_seconds = (
        sum(pair["ai_duration_seconds"] for pair in period_pairs)
        if measured_available
        else None
    )
    measured_saved_seconds = (
        sum(pair["saved_seconds"] for pair in period_pairs)
        if measured_available
        else None
    )
    time_reduction_percentage = (
        measured_saved_seconds / measured_manual_seconds * 100
        if measured_manual_seconds
        else None
    )

    documents_in_range: dict[str, Mapping[str, Any]] = {}
    eligible_approved: set[str] = set()
    pending_approval: set[str] = set()
    for document in documents:
        document_id = str(document.get("document_id") or "")
        created_at = _as_ist(str(document.get("created_at") or ""))
        if not document_id or created_at is None:
            continue
        if date_from <= created_at.date() <= date_to:
            documents_in_range[document_id] = document
            if (
                document.get("status") == "Awaiting Approval"
                and document.get("reviewed_by_user_id")
            ):
                pending_approval.add(document_id)
        approval_at = _as_ist(str(document.get("approval_timestamp") or ""))
        if (
            document.get("export_eligible")
            and approval_at is not None
            and date_from <= approval_at.date() <= date_to
        ):
            eligible_approved.add(document_id)

    approved_documents = set()
    for event in approval_events:
        event_at = _as_ist(str(event.get("occurred_at") or ""))
        document_id = str(event.get("document_id") or "")
        if (
            document_id
            and event_at is not None
            and date_from <= event_at.date() <= date_to
        ):
            approved_documents.add(document_id)
    approved_documents.update(eligible_approved)

    daily_pairs: dict[date, list[Mapping[str, Any]]] = defaultdict(list)
    for pair in period_pairs:
        daily_pairs[pair["completed_at_ist"].date()].append(pair)
    daily_hours_saved = []
    for day in _date_range(date_from, date_to):
        day_pairs = daily_pairs.get(day, [])
        daily_hours_saved.append(
            {
                "date": day.isoformat(),
                "pair_count": len(day_pairs),
                "hours_saved": (
                    sum(float(pair["saved_seconds"]) for pair in day_pairs) / 3600
                    if day_pairs
                    else None
                ),
            }
        )

    today = (now or datetime.now(IST)).astimezone(IST).date()
    current_week_start = today - timedelta(days=today.weekday())
    trend_start = current_week_start - timedelta(weeks=_TREND_WEEKS - 1)
    trend_pairs: dict[date, list[Mapping[str, Any]]] = defaultdict(list)
    for pair in pairs:
        completed_day = pair["completed_at_ist"].date()
        week_start = completed_day - timedelta(days=completed_day.weekday())
        if trend_start <= week_start <= current_week_start:
            trend_pairs[week_start].append(pair)
    weekly_trend = []
    for week_index in range(_TREND_WEEKS):
        week_start = trend_start + timedelta(weeks=week_index)
        week_pairs = trend_pairs.get(week_start, [])
        weekly_trend.append(
            {
                "week_start": week_start.isoformat(),
                "pair_count": len(week_pairs),
                "hours_saved": (
                    sum(float(pair["saved_seconds"]) for pair in week_pairs) / 3600
                    if week_pairs
                    else None
                ),
            }
        )

    baseline_pair_count = len(pairs)
    estimated_hours_saved = None
    average_baseline_saved_seconds = None
    if baseline_pair_count:
        average_baseline_saved_seconds = (
            sum(float(pair["saved_seconds"]) for pair in pairs) / baseline_pair_count
        )
        estimated_hours_saved = (
            average_baseline_saved_seconds * len(eligible_approved) / 3600
        )

    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "timezone": "Asia/Kolkata (IST, UTC+05:30)",
        "documents_processed": len(documents_in_range),
        "documents_approved": len(approved_documents),
        "pending_approval": len(pending_approval),
        "eligible_approved_documents": len(eligible_approved),
        "measured_pair_count": len(period_pairs),
        "measured_data_available": measured_available,
        "measured_manual_seconds": measured_manual_seconds,
        "measured_ai_assisted_seconds": measured_ai_seconds,
        "measured_hours_saved": (
            measured_saved_seconds / 3600 if measured_saved_seconds is not None else None
        ),
        "estimated_operational_hours_saved": estimated_hours_saved,
        "estimate_baseline_pair_count": baseline_pair_count,
        "average_benchmark_saved_seconds": average_baseline_saved_seconds,
        "time_reduction_percentage": time_reduction_percentage,
        "daily_hours_saved": daily_hours_saved,
        "weekly_historical_trend": weekly_trend,
        "assumptions": {
            "measured_formula": (
                "SUM(manual seconds - AI-assisted end-to-end seconds) / 3600"
            ),
            "measured_pair_scope": (
                "Unique confirmed, completed benchmark pairs using the same fictional "
                "purchase-order sample and elapsed wall-clock time basis."
            ),
            "ai_assisted_duration": (
                "Completed benchmark end-to-end duration includes PDF reading, AI "
                "extraction, human review, corrections, approval, and Excel generation."
            ),
            "estimate_formula": (
                "Average saved seconds across all eligible confirmed purchase-order "
                "benchmark pairs multiplied by current, export-eligible documents "
                "approved in the selected range, divided by 3600."
            ),
            "estimate_limitation": (
                "Estimated savings are not individually measured; the benchmark average "
                "is assumed comparable to each approved purchase order."
            ),
            "negative_savings": "Negative measured and estimated savings are retained.",
            "approval_count": (
                "Distinct document IDs with an approval event in the selected range; "
                "currently approved revisions also count when their approval event is "
                "not available."
            ),
        },
    }


def get_weekly_productivity_report(
    *,
    period: str = "current_week",
    date_from: str | None = None,
    date_to: str | None = None,
    organization_id: str | None = None,
    database_path: str | Path | None = None,
) -> dict[str, Any]:
    start, end = resolve_productivity_range(
        period,
        date_from=date_from,
        date_to=date_to,
    )
    records = get_productivity_records(
        organization_id=organization_id,
        database_path=database_path,
    )
    runs = list_benchmark_runs(
        organization_id=organization_id,
        database_path=database_path,
    )
    pairings = list_benchmark_pairings(
        organization_id=organization_id,
        database_path=database_path,
    )
    return build_weekly_productivity_report(
        documents=records["documents"],
        approval_events=records["approval_events"],
        runs=runs,
        pairings=pairings,
        date_from=start,
        date_to=end,
    )
