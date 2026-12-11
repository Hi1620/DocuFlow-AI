from datetime import datetime, timezone
from io import BytesIO
import json

import openpyxl
import pytest

from modules.benchmark import (
    BenchmarkError,
    begin_ai_processing,
    complete_ai_run,
    calculate_business_impact,
    calculate_paired_results,
    compare_sample_extraction,
    create_benchmark_report_workbook,
    fail_ai_run,
    get_benchmark_run,
    list_benchmark_pairings,
    list_pairable_benchmark_runs,
    load_expected_extractions,
    pair_existing_benchmark_runs,
    record_user_reported_manual_duration,
    save_ai_extraction,
    save_ai_review,
    start_ai_run,
    summarize_benchmarks,
    update_benchmark_run,
    validate_existing_pair,
)
from modules.ai_engine import PurchaseOrder
from modules.excel_export import (
    ExportNotAllowedError,
    create_benchmark_workbook,
    create_blank_purchase_order_template,
)
from modules.review_workflow import purchase_order_for_review

SAMPLE = "po_01_standard.pdf"


def _finished_ai_run(path, manual_run):
    run = start_ai_run(
        SAMPLE,
        paired_manual_run_id=manual_run["run_id"],
        database_path=path,
    )
    run = begin_ai_processing(run["run_id"], database_path=path)
    expected = load_expected_extractions()[SAMPLE]
    return save_ai_extraction(
        run["run_id"],
        expected,
        initial_reviewed_data=expected,
        pdf_reading_duration_seconds=0.1,
        ai_extraction_duration_seconds=1.0,
        model_name="qwen2.5:1.5b",
        model_loaded_before_run=False,
        database_path=path,
    )


def _completed_ai_run(path, *, duration_seconds):
    run = start_ai_run(SAMPLE, database_path=path)
    run = begin_ai_processing(run["run_id"], database_path=path)
    expected = load_expected_extractions()[SAMPLE]
    run = save_ai_extraction(
        run["run_id"],
        expected,
        initial_reviewed_data=expected,
        pdf_reading_duration_seconds=0.1,
        ai_extraction_duration_seconds=1.0,
        model_name="qwen2.5:1.5b",
        model_loaded_before_run=False,
        database_path=path,
    )
    save_ai_review(
        run["run_id"],
        expected,
        [],
        database_path=path,
    )
    completed = complete_ai_run(
        run["run_id"],
        approval_timestamp="2026-12-10T12:00:00+00:00",
        approval_duration_seconds=0.1,
        excel_generation_duration_seconds=0.1,
        database_path=path,
    )
    return update_benchmark_run(
        completed["run_id"],
        {"total_end_to_end_duration_seconds": duration_seconds},
        database_path=path,
    )


def test_manual_measurement_requires_real_positive_duration_and_declares_basis(
    tmp_path,
) -> None:
    path = tmp_path / "benchmark.db"
    with pytest.raises(BenchmarkError):
        record_user_reported_manual_duration(
            SAMPLE,
            0,
            time_basis="active_work",
            database_path=path,
        )

    run = record_user_reported_manual_duration(
        SAMPLE,
        180,
        time_basis="active_work",
        database_path=path,
    )

    assert run["manual_entry_duration_seconds"] == 180
    assert run["measurement_source"] == "user_reported"
    assert run["time_basis"] == "active_work"


def test_ai_run_is_claimed_once_before_processing(tmp_path) -> None:
    path = tmp_path / "benchmark.db"
    run = start_ai_run(SAMPLE, database_path=path)

    claimed = begin_ai_processing(run["run_id"], database_path=path)

    assert claimed["status"] == "processing"
    with pytest.raises(BenchmarkError, match="already processing"):
        begin_ai_processing(run["run_id"], database_path=path)


def test_only_completed_pairs_count_and_negative_savings_are_kept(tmp_path) -> None:
    path = tmp_path / "benchmark.db"
    manual = record_user_reported_manual_duration(
        SAMPLE,
        100,
        time_basis="elapsed_wall_clock",
        database_path=path,
    )
    ai = _finished_ai_run(path, manual)
    ai["status"] = "completed"
    ai["total_end_to_end_duration_seconds"] = 120
    ai["created_at"] = "2026-01-02T00:00:00+00:00"
    manual["created_at"] = "2026-01-01T00:00:00+00:00"

    result = calculate_paired_results([ai, manual])

    assert len(result) == 1
    assert result[0]["saved_seconds"] == -20
    assert result[0]["saved_percent"] == -20

    incomplete = dict(ai, status="review_required")
    assert calculate_paired_results([manual, incomplete]) == []


def test_expected_extraction_compares_nulls_dates_decimals_and_unicode() -> None:
    expected = load_expected_extractions()[SAMPLE]
    actual = json.loads(json.dumps(expected))
    actual["buyer_customer_name"] = "Northstar  Outfitters"
    actual["line_items"][0]["product_description"] = (
        actual["line_items"][0].pop("product_name")
    )
    actual["line_items"][0]["quantity"] = "120.0"
    actual["purchase_order_date"] = "12 April 2026"

    result = compare_sample_extraction(SAMPLE, actual)

    assert result.exact_document_match
    assert result.accuracy == 1
    assert result.missing_field_count == 0


def test_ambiguous_date_and_unexpected_fields_reduce_accuracy() -> None:
    expected = load_expected_extractions()[SAMPLE]
    actual = json.loads(json.dumps(expected))
    actual["purchase_order_date"] = "04/12/2026"
    actual["unexpected"] = "value"

    result = compare_sample_extraction(SAMPLE, actual)

    assert not result.exact_document_match
    assert result.incorrect_field_count == 2


def test_missing_baseline_does_not_create_savings_or_projection() -> None:
    assert summarize_benchmarks([])["average_time_saved_seconds"] is None
    with pytest.raises(BenchmarkError):
        calculate_business_impact(
            10,
            documents_per_day=-1,
            working_days_per_month=20,
            employee_hourly_cost_inr=200,
        )

    impact = calculate_business_impact(
        -30,
        documents_per_day=10,
        working_days_per_month=20,
        employee_hourly_cost_inr=200,
    )
    assert impact.monthly_hours_saved == pytest.approx(-5 / 3)
    assert impact.monthly_staff_time_value_inr == pytest.approx(-1000 / 3)


def test_blank_template_and_approved_benchmark_workbook_contents(tmp_path) -> None:
    template = openpyxl.load_workbook(
        BytesIO(create_blank_purchase_order_template(2))
    )
    assert template.sheetnames == [
        "PO Summary",
        "Purchase Order Data",
        "Product Analysis",
        "Validation and Audit",
    ]
    assert template["PO Summary"]["A2"].value == "BLANK PURCHASE ORDER TEMPLATE"
    assert "not an approved business record" in template["PO Summary"]["A3"].value
    assert template["Purchase Order Data"]["A1"].value == "Purchase order number"

    with pytest.raises(ExportNotAllowedError):
        create_benchmark_workbook(
            run_id="unapproved",
            document_name=SAMPLE,
            reviewed_data={},
            corrections=[],
            approval_timestamp="2026-01-01T00:00:00+00:00",
            ai_extraction_duration=1,
            approval_confirmed=False,
        )

    source = PurchaseOrder.model_validate(load_expected_extractions()[SAMPLE])
    reviewed = purchase_order_for_review(source)
    workbook = openpyxl.load_workbook(
        BytesIO(
            create_benchmark_workbook(
                run_id="approved",
                document_name=SAMPLE,
                reviewed_data=reviewed,
                corrections=[
                    {
                        "field_name": "product_description",
                        "original_value": "Original",
                        "corrected_value": "Corrected",
                        "line_number": 2,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    }
                ],
                approval_timestamp="2026-01-01T00:00:00+00:00",
                ai_extraction_duration=1.25,
                approval_confirmed=True,
                benchmark_metrics={
                    "expected_field_count": 12,
                    "raw_correct_field_count": 9,
                    "raw_accuracy": 0.75,
                    "raw_exact_document_match": False,
                    "final_correct_field_count": 12,
                    "final_accuracy": 1.0,
                    "final_exact_document_match": True,
                    "total_end_to_end_duration_seconds": 18.5,
                    "raw_extraction": load_expected_extractions()[SAMPLE],
                    "ollama_metrics": {
                        "model_load_seconds": 0.25,
                        "prompt_tokens": 48,
                    },
                },
            )
        )
    )
    assert workbook.sheetnames == [
        "PO Summary",
        "Purchase Order Data",
        "Product Analysis",
        "Validation and Audit",
    ]
    assert workbook["PO Summary"]["A2"].value == "BENCHMARK REPORT"
    assert "not an approved business record" in workbook["PO Summary"]["A3"].value
    assert workbook["Purchase Order Data"]["A2"].value == "GF-PO-1001"
    assert workbook["Product Analysis"].max_row >= 3
    assert workbook["Validation and Audit"].max_row >= 2
    metric_values = {
        row[0].value: row[1].value
        for row in workbook["Validation and Audit"].iter_rows(min_col=1, max_col=2)
    }
    assert metric_values["Raw extraction accuracy"] == 0.75
    assert metric_values["Final reviewed accuracy"] == 1
    assert metric_values["AI end-to-end duration (seconds)"] == 18.5
    assert metric_values["Model load duration (seconds)"] == 0.25
    assert metric_values["Prompt tokens"] == 48
    audit_values = [
        cell.value
        for row in workbook["Validation and Audit"].iter_rows()
        for cell in row
    ]
    assert "Not applicable — not an approved business record" in [
        cell.value for row in workbook["PO Summary"].iter_rows() for cell in row
    ]
    assert "Authorized" not in audit_values
    assert "Approved" not in audit_values


def test_benchmark_export_rejects_financial_validation_errors() -> None:
    invalid_source = PurchaseOrder.model_validate(
        load_expected_extractions()["po_04_incorrect_total.pdf"]
    )
    invalid_review = purchase_order_for_review(invalid_source)

    with pytest.raises(ExportNotAllowedError, match="blocking validation"):
        create_benchmark_workbook(
            run_id="invalid",
            document_name="po_04_incorrect_total.pdf",
            reviewed_data=invalid_review,
            corrections=[],
            approval_timestamp="2026-01-01T00:00:00+00:00",
            ai_extraction_duration=1,
            approval_confirmed=True,
        )


def test_benchmark_export_separates_runs_pairs_and_methodology(tmp_path) -> None:
    report = openpyxl.load_workbook(
        BytesIO(create_benchmark_report_workbook([], hardware_description="Test PC"))
    )
    assert report.sheetnames == ["Benchmark Runs", "Paired Results", "Methodology"]
    assert report["Benchmark Runs"]["A1"].value == "Run ID"
    assert report["Paired Results"]["A1"].value == "Sample document"
    methodology = {
        row[0].value: row[1].value
        for row in report["Methodology"].iter_rows(min_row=2)
    }
    assert methodology["Hardware configuration"] == "Test PC"
    assert "negative" in methodology["Time saved"].lower()


def test_existing_runs_pair_explicitly_without_changing_original_measurements(tmp_path) -> None:
    path = tmp_path / "benchmark.db"
    manual = record_user_reported_manual_duration(
        SAMPLE,
        229.497183,
        time_basis="elapsed_wall_clock",
        database_path=path,
    )
    manual_timestamps = {
        key: manual[key]
        for key in ("started_at", "completed_at", "created_at", "updated_at")
    }

    # This earlier review-required attempt is still linked to the manual run.
    incomplete = _finished_ai_run(path, manual)
    ai = _completed_ai_run(path, duration_seconds=82.059)
    ai_timestamps = {
        key: ai[key]
        for key in ("started_at", "completed_at", "created_at", "updated_at")
    }
    failed = start_ai_run(SAMPLE, database_path=path)
    fail_ai_run(failed["run_id"], "Test failure", database_path=path)

    assert manual["run_id"] in {
        run["run_id"] for run in list_pairable_benchmark_runs("manual", database_path=path)
    }
    assert ai["run_id"] in {
        run["run_id"] for run in list_pairable_benchmark_runs("ai_assisted", database_path=path)
    }
    assert validate_existing_pair(manual, ai) == []
    with pytest.raises(BenchmarkError, match="Confirm"):
        pair_existing_benchmark_runs(
            manual["run_id"],
            ai["run_id"],
            output_requirements_confirmed=False,
            database_path=path,
        )

    pairing = pair_existing_benchmark_runs(
        manual["run_id"],
        ai["run_id"],
        output_requirements_confirmed=True,
        database_path=path,
    )
    assert pairing["output_requirements_version"] == "purchase-order-fields-v1"
    refreshed_manual = get_benchmark_run(manual["run_id"], database_path=path)
    refreshed_ai = get_benchmark_run(ai["run_id"], database_path=path)
    assert {key: refreshed_manual[key] for key in manual_timestamps} == manual_timestamps
    assert {key: refreshed_ai[key] for key in ai_timestamps} == ai_timestamps
    assert refreshed_manual["manual_entry_duration_seconds"] == 229.497183
    assert refreshed_ai["total_end_to_end_duration_seconds"] == 82.059
    assert get_benchmark_run(incomplete["run_id"], database_path=path)["status"] == "review_required"

    runs = [
        refreshed_manual,
        refreshed_ai,
        get_benchmark_run(incomplete["run_id"], database_path=path),
        get_benchmark_run(failed["run_id"], database_path=path),
    ]
    summary = summarize_benchmarks(runs)
    assert summary["paired_run_count"] == 1
    assert summary["average_time_saved_seconds"] == pytest.approx(147.438183)
    assert summary["average_time_saved_percent"] == pytest.approx(
        147.438183 / 229.497183 * 100
    )
    assert summary["raw_accuracy_denominator"] == 50
    assert summary["raw_extraction_attempt_count"] == 2
    assert summary["repeated_raw_extraction_attempt_count"] == 1
    assert summary["final_accuracy_denominator"] == 25
    assert summary["final_accuracy_run_count"] == 1
    assert summary["failed_ai_attempt_count"] == 1
    assert summary["incomplete_ai_run_count"] == 1
    assert len(list_benchmark_pairings(database_path=path)) == 1
    assert list_pairable_benchmark_runs("manual", database_path=path) == []
    assert list_pairable_benchmark_runs("ai_assisted", database_path=path) == []
    with pytest.raises(BenchmarkError, match="already been paired"):
        pair_existing_benchmark_runs(
            manual["run_id"],
            ai["run_id"],
            output_requirements_confirmed=True,
            database_path=path,
        )

    report = openpyxl.load_workbook(
        BytesIO(
            create_benchmark_report_workbook(
                runs,
                pairings=list_benchmark_pairings(database_path=path),
            )
        )
    )
    assert report.sheetnames == [
        "Benchmark Runs",
        "Paired Results",
        "Pairing Audit",
        "Methodology",
    ]
    assert report["Paired Results"]["D2"].value == pytest.approx(147.438183)
    assert report["Pairing Audit"]["K2"].value is True
    method = {
        row[0].value: row[1].value
        for row in report["Methodology"].iter_rows(min_row=2)
    }
    assert "2 saved extraction outputs" in method["Raw extraction accuracy population"]
    assert "1 completed AI-assisted runs" in method["Final approved accuracy population"]


def test_existing_pair_validation_rejects_mismatched_sample_and_timing_basis() -> None:
    manual = {
        "processing_method": "manual",
        "status": "completed",
        "sample_document_reference": SAMPLE,
        "time_basis": "active_work",
        "measurement_source": "user_reported",
        "manual_entry_duration_seconds": 229.5,
    }
    ai = {
        "processing_method": "ai_assisted",
        "status": "completed",
        "sample_document_reference": "po_02_alternate_layout.pdf",
        "time_basis": "elapsed_wall_clock",
        "measurement_source": "locally_measured",
        "total_end_to_end_duration_seconds": 82.1,
        "expected_field_count": 25,
    }

    issues = validate_existing_pair(manual, ai)

    assert any("same sample document" in issue for issue in issues)
    assert any("elapsed wall-clock" in issue for issue in issues)


def test_ai_benchmark_records_raw_accuracy_without_touching_operational_documents(
    tmp_path, monkeypatch
) -> None:
    monkeypatch.setenv("DOCUFLOW_DATA_DIR", str(tmp_path / "isolated-data"))
    run = start_ai_run(SAMPLE)
    begin_ai_processing(run["run_id"])
    expected = load_expected_extractions()[SAMPLE]
    saved = save_ai_extraction(
        run["run_id"],
        expected,
        initial_reviewed_data=expected,
        pdf_reading_duration_seconds=0.1,
        ai_extraction_duration_seconds=1,
        model_name="qwen2.5:1.5b",
        model_loaded_before_run=False,
    )
    summary = summarize_benchmarks([saved])

    assert saved["status"] == "review_required"
    assert summary["raw_accuracy"] == 1
    assert summary["raw_accuracy_denominator"] == saved["expected_field_count"]
    assert get_benchmark_run(run["run_id"])["status"] == "review_required"


def test_ollama_metrics_are_persisted_without_changing_manual_baseline(tmp_path) -> None:
    path = tmp_path / "benchmark.db"
    manual = record_user_reported_manual_duration(
        SAMPLE,
        229.5,
        time_basis="elapsed_wall_clock",
        database_path=path,
    )
    run = start_ai_run(
        SAMPLE,
        paired_manual_run_id=manual["run_id"],
        database_path=path,
    )
    begin_ai_processing(run["run_id"], database_path=path)
    expected = load_expected_extractions()[SAMPLE]
    metrics = {
        "model_load_seconds": 2.0,
        "prompt_evaluation_seconds": 3.0,
        "token_generation_seconds": 4.0,
        "request_elapsed_seconds": 9.0,
        "wall_clock_seconds": 9.2,
        "lock_wait_seconds": 0.1,
        "prompt_tokens": 400,
        "generated_tokens": 44,
    }

    saved = save_ai_extraction(
        run["run_id"],
        expected,
        initial_reviewed_data=expected,
        pdf_reading_duration_seconds=0.1,
        ai_extraction_duration_seconds=9.0,
        model_name="qwen2.5:1.5b",
        model_loaded_before_run=False,
        ollama_metrics=metrics,
        database_path=path,
    )
    refreshed_manual = get_benchmark_run(manual["run_id"], database_path=path)
    workbook = openpyxl.load_workbook(
        BytesIO(create_benchmark_report_workbook([refreshed_manual, saved]))
    )
    rows = list(workbook["Benchmark Runs"].values)
    headers = rows[0]
    ai_row = next(row for row in rows[1:] if row[0] == run["run_id"])

    assert saved["ollama_metrics"] == metrics
    assert refreshed_manual["manual_entry_duration_seconds"] == 229.5
    assert refreshed_manual["status"] == "completed"
    assert ai_row[headers.index("Model load seconds")] == 2.0
    assert ai_row[headers.index("Prompt evaluation seconds")] == 3.0
    assert ai_row[headers.index("Generated tokens")] == 44
