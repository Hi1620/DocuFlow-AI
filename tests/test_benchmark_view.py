from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from modules.ai_engine import ExtractionResult, OllamaError, PurchaseOrder
from modules.benchmark import (
    begin_ai_processing,
    complete_ai_run,
    get_benchmark_run,
    list_benchmark_pairings,
    load_expected_extractions,
    record_user_reported_manual_duration,
    save_ai_extraction,
    save_ai_review,
    start_ai_run,
    update_benchmark_run,
)
from modules.database import get_database_path, list_documents


def _reports_page() -> AppTest:
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(app_path, default_timeout=20).run()
    next(button for button in app.button if button.label == "Business Reports").click().run()
    return app


def test_reports_page_offers_manual_template_without_recording_a_fake_baseline() -> None:
    app = _reports_page()

    assert not app.exception
    assert any(item.label == "Start manual timer" for item in app.button)
    assert any("No completed manual/AI benchmark pairs" in item.value for item in app.info)


def test_reports_page_pairs_existing_runs_only_after_explicit_confirmation() -> None:
    database_path = get_database_path()
    sample_name = "po_01_standard.pdf"
    expected = load_expected_extractions()[sample_name]
    manual = record_user_reported_manual_duration(
        sample_name,
        229.5,
        time_basis="elapsed_wall_clock",
        database_path=database_path,
    )
    ai = start_ai_run(sample_name, database_path=database_path)
    ai = begin_ai_processing(ai["run_id"], database_path=database_path)
    ai = save_ai_extraction(
        ai["run_id"],
        expected,
        initial_reviewed_data=expected,
        pdf_reading_duration_seconds=0.1,
        ai_extraction_duration_seconds=1.0,
        model_name="qwen2.5:1.5b",
        model_loaded_before_run=False,
        database_path=database_path,
    )
    save_ai_review(ai["run_id"], expected, [], database_path=database_path)
    ai = complete_ai_run(
        ai["run_id"],
        approval_timestamp="2026-12-10T12:00:00+00:00",
        approval_duration_seconds=0.1,
        excel_generation_duration_seconds=0.1,
        database_path=database_path,
    )
    update_benchmark_run(
        ai["run_id"],
        {"total_end_to_end_duration_seconds": 82.1},
        database_path=database_path,
    )

    app = _reports_page()
    next(
        item for item in app.selectbox if item.label == "Completed manual run"
    ).set_value(manual["run_id"]).run()
    next(
        item for item in app.selectbox if item.label == "Completed AI-assisted run"
    ).set_value(ai["run_id"]).run()

    assert not app.exception
    assert any("Pair preview only" in item.value for item in app.info)
    confirm_button = next(
        item for item in app.button if item.label == "Confirm pair existing runs"
    )
    assert confirm_button.disabled
    next(
        item
        for item in app.checkbox
        if "confirm both runs used the same purchase-order output requirements" in item.label
    ).check().run()
    next(
        item for item in app.button if item.label == "Confirm pair existing runs"
    ).click().run()

    assert not app.exception
    assert any(
        item.label == "Completed pairs" and item.value == "1"
        for item in app.metric
    )
    assert len(list_benchmark_pairings(database_path=database_path)) == 1
    assert get_benchmark_run(ai["run_id"], database_path=database_path)["status"] == "completed"


def test_mocked_ai_benchmark_stays_separate_from_operational_documents() -> None:
    from modules.pdf_reader import render_pdf_page

    sample_name = "po_01_standard.pdf"
    sample_path = Path(__file__).resolve().parents[1] / "sample_data" / sample_name
    expected = load_expected_extractions()[sample_name]
    extracted = PurchaseOrder.model_validate(expected)
    result = ExtractionResult(
        purchase_order=extracted,
        processing_seconds=0.25,
        model="qwen2.5:1.5b",
    )
    with (
        patch("views.benchmark.inspect_model_loaded", return_value=False),
        patch("views.benchmark.extract_purchase_order", return_value=result) as extract,
        patch(
            "views.benchmark.render_pdf_page",
            wraps=render_pdf_page,
        ) as render_page,
    ):
        app = _reports_page()
        uploader = next(item for item in app.file_uploader)
        uploader.set_value(
            (sample_name, sample_path.read_bytes(), "application/pdf")
        ).run()
        render_page.assert_not_called()
        next(button for button in app.button if button.label == "View preview").click().run()
        render_page.assert_called_once()
        next(button for button in app.button if button.label == "Hide preview").click().run()
        next(
            button
            for button in app.button
            if button.label == "Process this sample with local AI"
        ).click().run()
        app.run()

    assert not app.exception
    assert any("Extracted details" in item.value for item in app.markdown)
    run_id = app.session_state["benchmark_ai_active_run_id"]
    run = get_benchmark_run(run_id, database_path=get_database_path())
    assert app.session_state[f"benchmark_ai_preview_{run_id}"]["text"] == ""
    assert run is not None
    assert run["status"] == "review_required"
    assert run["raw_accuracy"] == 1
    assert list_documents(get_database_path()).empty
    extract.assert_called_once()
    assert render_page.call_count == 1


def test_ai_review_correction_approval_and_workbook_use_saved_revision() -> None:
    sample_name = "po_01_standard.pdf"
    sample_path = Path(__file__).resolve().parents[1] / "sample_data" / sample_name
    expected = load_expected_extractions()[sample_name]
    incorrect = dict(expected, purchase_order_number="GF-PO-1000")
    result = ExtractionResult(
        purchase_order=PurchaseOrder.model_validate(incorrect),
        processing_seconds=0.25,
        model="qwen2.5:1.5b",
    )
    with (
        patch("views.benchmark.inspect_model_loaded", return_value=False),
        patch("views.benchmark.extract_purchase_order", return_value=result),
    ):
        app = _reports_page()
        next(item for item in app.file_uploader).set_value(
            (sample_name, sample_path.read_bytes(), "application/pdf")
        ).run()
        next(
            button
            for button in app.button
            if button.label == "Process this sample with local AI"
        ).click().run()
        next(
            field
            for field in app.text_input
            if field.label == "Purchase order number"
        ).set_value(expected["purchase_order_number"])
        next(
            button
            for button in app.form_submit_button
            if button.label == "Save reviewed fields"
        ).click().run()

        assert not app.exception
        run_id = app.session_state["benchmark_ai_active_run_id"]
        saved = get_benchmark_run(run_id, database_path=get_database_path())
        assert saved["reviewed_data"]["purchase_order_number"] == expected["purchase_order_number"], saved
        assert saved["correction_count"] == 1
        assert saved["correction_history"][0]["field_name"] == "purchase_order_number"

        next(
            field for field in app.text_input if field.label == "Reviewer name"
        ).set_value("Fictional QA reviewer").run()
        next(
            checkbox
            for checkbox in app.checkbox
            if checkbox.label == "I checked the reviewed fields against the original PDF."
        ).check().run()
        approval = next(
            button
            for button in app.button
            if button.label == "Approve and generate benchmark Excel"
        )
        assert not approval.disabled
        approval.click().run()

    assert not app.exception
    completed = get_benchmark_run(run_id, database_path=get_database_path())
    assert completed["status"] == "completed"
    assert completed["raw_accuracy"] < completed["final_accuracy"]
    assert completed["final_accuracy"] == 1
    assert app.session_state["benchmark_ai_workbook"]["bytes"]
    assert list_documents(get_database_path()).empty


def test_financial_error_blocks_benchmark_approval_and_workbook() -> None:
    sample_name = "po_04_incorrect_total.pdf"
    sample_path = Path(__file__).resolve().parents[1] / "sample_data" / sample_name
    expected = load_expected_extractions()[sample_name]
    result = ExtractionResult(
        purchase_order=PurchaseOrder.model_validate(expected),
        processing_seconds=0.25,
        model="qwen2.5:1.5b",
    )
    with (
        patch("views.benchmark.inspect_model_loaded", return_value=False),
        patch("views.benchmark.extract_purchase_order", return_value=result),
    ):
        app = _reports_page()
        next(
            item
            for item in reversed(app.selectbox)
            if item.label == "Fictional purchase order"
        ).set_value(sample_name).run()
        next(item for item in app.file_uploader).set_value(
            (sample_name, sample_path.read_bytes(), "application/pdf")
        ).run()
        next(
            button
            for button in app.button
            if button.label == "Process this sample with local AI"
        ).click().run()

    assert not app.exception
    approval = next(
        button
        for button in app.button
        if button.label == "Approve and generate benchmark Excel"
    )
    assert approval.disabled
    assert any("grand total" in item.value.lower() for item in app.error)
    run = get_benchmark_run(
        app.session_state["benchmark_ai_active_run_id"],
        database_path=get_database_path(),
    )
    assert run["status"] == "review_required"


def test_failed_benchmark_can_be_retried_without_saving_partial_extraction() -> None:
    sample_name = "po_01_standard.pdf"
    sample_path = Path(__file__).resolve().parents[1] / "sample_data" / sample_name
    with (
        patch("views.benchmark.inspect_model_loaded", return_value=False),
        patch(
            "views.benchmark.extract_purchase_order",
            side_effect=OllamaError("The local AI request timed out."),
        ) as extract,
    ):
        app = _reports_page()
        next(item for item in app.file_uploader).set_value(
            (sample_name, sample_path.read_bytes(), "application/pdf")
        ).run()
        next(
            button
            for button in app.button
            if button.label == "Process this sample with local AI"
        ).click().run()
        run_id = app.session_state["benchmark_ai_active_run_id"]
        failed = get_benchmark_run(run_id, database_path=get_database_path())

        assert failed["status"] == "failed"
        assert failed["raw_extraction"] is None
        assert "timed out" in failed["failure_message"]
        extract.assert_called_once()

        app.run()
        next(
            button
            for button in app.button
            if button.label == "Retry with a new benchmark run"
        ).click().run()

    assert not app.exception
    assert get_benchmark_run(run_id, database_path=get_database_path())["status"] == "failed"
