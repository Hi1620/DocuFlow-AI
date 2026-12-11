import pandas as pd
import plotly.express as px
import streamlit as st

from modules.benchmark import (
    calculate_business_impact,
    calculate_paired_results,
    calculate_time_savings,
    create_benchmark_report_workbook,
    list_benchmark_pairings,
    list_benchmark_runs,
    list_pairable_benchmark_runs,
    pair_existing_benchmark_runs,
    summarize_benchmarks,
    validate_existing_pair,
)
from modules.database import get_metrics, list_documents
from views.benchmark import render_benchmark_workflows
from views.ui import render_empty_state, render_kpis, render_section_header, style_figure


def _duration_label(value: object) -> str:
    if not isinstance(value, (int, float)):
        return "Not measured"
    return f"{float(value):.1f} sec"


def _pair_run_label(run: dict) -> str:
    duration_field = (
        "manual_entry_duration_seconds"
        if run["processing_method"] == "manual"
        else "total_end_to_end_duration_seconds"
    )
    duration = float(run[duration_field])
    return (
        f"{str(run['sample_document_reference']).replace('.pdf', '').replace('_', ' ').title()} · "
        f"{duration:.1f}s · {run.get('measurement_source') or 'source unknown'} · "
        f"{str(run['run_id'])[:8]}"
    )


def _render_existing_pairing() -> None:
    st.markdown("##### Pair existing benchmark runs")
    st.caption(
        "Select completed runs to compare. The app checks sample, output-field count, "
        "and elapsed wall-clock methodology; you must confirm equivalent task requirements "
        "before the pair is recorded."
    )
    manual_runs = list_pairable_benchmark_runs("manual")
    ai_runs = list_pairable_benchmark_runs("ai_assisted")
    manual_by_id = {str(run["run_id"]): run for run in manual_runs}
    ai_by_id = {str(run["run_id"]): run for run in ai_runs}
    if st.session_state.get("benchmark_pair_manual_run") not in {
        None,
        "",
        *manual_by_id,
    }:
        del st.session_state["benchmark_pair_manual_run"]
    if st.session_state.get("benchmark_pair_ai_run") not in {
        None,
        "",
        *ai_by_id,
    }:
        del st.session_state["benchmark_pair_ai_run"]

    manual_run_id = st.selectbox(
        "Completed manual run",
        options=[""] + list(manual_by_id),
        format_func=lambda run_id: (
            "Select a manual run" if not run_id else _pair_run_label(manual_by_id[run_id])
        ),
        key="benchmark_pair_manual_run",
    )
    ai_run_id = st.selectbox(
        "Completed AI-assisted run",
        options=[""] + list(ai_by_id),
        format_func=lambda run_id: (
            "Select an AI-assisted run" if not run_id else _pair_run_label(ai_by_id[run_id])
        ),
        key="benchmark_pair_ai_run",
    )

    if not manual_run_id or not ai_run_id:
        if not manual_runs or not ai_runs:
            st.info(
                f"Pairable completed runs: {len(manual_runs)} manual and {len(ai_runs)} "
                "AI-assisted. Failed or incomplete runs cannot be paired."
            )
        return

    manual = manual_by_id[manual_run_id]
    ai = ai_by_id[ai_run_id]
    issues = validate_existing_pair(manual, ai)
    if issues:
        st.error("This selection cannot be paired: " + " ".join(issues))
        return

    if not manual.get("output_requirements_version") or not ai.get(
        "output_requirements_version"
    ):
        st.warning(
            "At least one legacy run does not store an output-requirements version. "
            "Review the run details and confirm that both used the same purchase-order "
            "fields and task scope."
        )
    savings = calculate_time_savings(
        float(manual["manual_entry_duration_seconds"]),
        float(ai["total_end_to_end_duration_seconds"]),
    )
    if savings is None:
        st.error("The selected runs do not have comparable recorded durations.")
        return
    st.info(
        f"Pair preview only — manual {float(manual['manual_entry_duration_seconds']):.3f}s, "
        f"AI end-to-end {float(ai['total_end_to_end_duration_seconds']):.3f}s; "
        f"if confirmed, time reduction is {savings.saved_seconds:.1f}s "
        f"({savings.saved_percent:.2f}%). No report metric changes before confirmation."
    )
    confirmed = st.checkbox(
        "I confirm both runs used the same purchase-order output requirements and comparable elapsed wall-clock task scope.",
        key=f"benchmark_pair_confirm_{manual_run_id}_{ai_run_id}",
    )
    if st.button(
        "Confirm pair existing runs",
        type="primary",
        disabled=not confirmed,
        key=f"benchmark_pair_submit_{manual_run_id}_{ai_run_id}",
    ):
        try:
            pairing = pair_existing_benchmark_runs(
                manual_run_id,
                ai_run_id,
                output_requirements_confirmed=confirmed,
            )
        except ValueError as exc:
            st.error(str(exc))
            return
        st.session_state["benchmark_pair_confirmation_message"] = (
            f"Paired {_pair_run_label(manual)} with {_pair_run_label(ai)}. "
            f"Confirmation recorded at {pairing['confirmed_at']}."
        )
        st.rerun()


def _render_operational_metrics() -> None:
    documents = list_documents()
    metrics_data = get_metrics()
    workflow_durations = pd.to_numeric(
        documents.get("total_workflow_duration", pd.Series(dtype=float)), errors="coerce"
    ).dropna()
    average_duration = (
        _duration_label(workflow_durations.mean()) if not workflow_durations.empty else "Not measured"
    )
    render_kpis(
        [
            ("Total documents", str(int(metrics_data.get("documents_processed") or 0)), None),
            ("Approved", str(int(metrics_data.get("approved_documents") or 0)), None),
            ("Rejected", str(int(metrics_data.get("rejected_documents") or 0)), None),
            ("Average workflow duration", average_duration, None),
            ("Corrections recorded", str(int(metrics_data.get("correction_count") or 0)), None),
            ("Documents corrected", str(int(metrics_data.get("documents_corrected") or 0)), None),
        ],
        columns=3,
    )

    render_section_header("Processing activity")
    if documents.empty:
        render_empty_state(
            "No operational activity yet",
            "Charts use saved operational records only; benchmark runs are kept separate.",
        )
        return
    activity = documents.copy()
    activity["Date"] = pd.to_datetime(activity["processed_at"], errors="coerce").dt.strftime(
        "%Y-%m-%d"
    )
    activity = activity.dropna(subset=["Date"])
    if not activity.empty:
        activity = (
            activity.groupby(["Date", "status"], dropna=False)
            .size()
            .reset_index(name="Documents")
        )
        chart = px.bar(
            activity,
            x="Date",
            y="Documents",
            color="status",
            barmode="stack",
            color_discrete_map={
                "Approved": "#15803D",
                "Needs Review": "#B45309",
                "Rejected": "#B91C1C",
            },
        )
        chart.update_xaxes(type="category")
        chart.update_layout(legend_title_text="Status")
        st.plotly_chart(
            style_figure(chart, height=270),
            use_container_width=True,
            config={"displayModeBar": False},
        )
    else:
        render_empty_state("Dates unavailable", "Saved records have no usable processing dates.")

    measured = documents.loc[documents["ai_extraction_duration"].notna()].copy()
    measured["AI extraction seconds"] = pd.to_numeric(
        measured["ai_extraction_duration"], errors="coerce"
    )
    measured = measured.dropna(subset=["AI extraction seconds"])
    if not measured.empty:
        render_section_header("AI extraction duration")
        measured["Document"] = measured["purchase_order_number"].fillna(
            measured["document_name"]
        )
        chart = px.bar(
            measured,
            x="Document",
            y="AI extraction seconds",
            color_discrete_sequence=["#0D9488"],
            hover_data=["status"],
        )
        st.plotly_chart(
            style_figure(chart, height=260),
            use_container_width=True,
            config={"displayModeBar": False},
        )
        st.caption(
            "Measured local extraction duration only; this is not employee handling time or "
            "a time-saved estimate."
        )


def _render_benchmark_summary() -> None:
    runs = list_benchmark_runs()
    summary = summarize_benchmarks(runs)
    confirmation_message = st.session_state.pop(
        "benchmark_pair_confirmation_message", None
    )
    if isinstance(confirmation_message, str):
        st.success(confirmation_message)
    render_section_header("Benchmark performance")
    st.caption(
        "Only completed, paired runs of the same bundled fictional PDF are compared. "
        "Negative time saved means the AI-assisted workflow took longer. Review time is "
        "elapsed wall-clock time and includes time away."
    )
    values = (
        ("Completed manual runs", str(summary["manual_run_count"])),
        ("Completed AI-assisted runs", str(summary["ai_run_count"])),
        ("Completed pairs", str(summary["paired_run_count"])),
        ("Average manual duration", _duration_label(summary["average_manual_seconds"])),
        (
            "AI-assisted end-to-end average",
            _duration_label(summary["average_ai_end_to_end_seconds"]),
        ),
        ("Paired average time saved", _duration_label(summary["average_time_saved_seconds"])),
        (
            "Average percentage time reduction",
            (
                f"{summary['average_time_saved_percent']:.2f}%"
                if summary["average_time_saved_percent"] is not None
                else "Not measured"
            ),
        ),
        (
            "Raw AI extraction accuracy",
            (
                f"{summary['raw_accuracy']:.1%} ({summary['raw_accuracy_denominator']} fields)"
                if summary["raw_accuracy"] is not None
                else "Not measured"
            ),
        ),
        (
            "Raw extraction attempts",
            (
                f"{summary['raw_extraction_attempt_count']} across "
                f"{summary['raw_accuracy_sample_count']} sample(s); "
                f"{summary['repeated_raw_extraction_attempt_count']} repeat(s)"
            ),
        ),
        (
            "Final approved accuracy",
            (
                f"{summary['final_accuracy']:.1%} ({summary['final_accuracy_denominator']} fields; "
                f"{summary['final_accuracy_run_count']} approved run(s))"
                if summary["final_accuracy"] is not None
                else "Not measured"
            ),
        ),
        ("AI runs requiring corrections", str(summary["documents_requiring_corrections"])),
        ("Failed AI attempts", str(summary["failed_ai_attempt_count"])),
        ("Incomplete AI runs", str(summary["incomplete_ai_run_count"])),
    )
    render_kpis(
        [(label, value, None) for label, value in values[:6]],
        columns=3,
    )
    with st.expander("Accuracy and run details"):
        detail_columns = st.columns(3)
        for index, (label, value) in enumerate(values[6:]):
            with detail_columns[index % len(detail_columns)]:
                help_text = None
                if label == "Raw AI extraction accuracy":
                    help_text = (
                        "Saved raw outputs from completed and review-required AI runs. "
                        "Repeated outputs count as separate attempts."
                    )
                elif label == "Final approved accuracy":
                    help_text = (
                        "Completed, approved AI runs with a saved final result; separate from "
                        "raw extraction accuracy."
                    )
                st.metric(label, value, help=help_text)

    _render_existing_pairing()

    paired = calculate_paired_results(runs)
    if paired:
        paired_frame = pd.DataFrame(paired)
        paired_frame["Sample"] = paired_frame["sample_document_reference"].str.replace(
            ".pdf", "", regex=False
        )
        paired_frame = paired_frame.rename(
            columns={
                "manual_duration_seconds": "Manual seconds",
                "ai_duration_seconds": "AI end-to-end seconds",
                "saved_seconds": "Time saved seconds",
            }
        )
        chart = px.bar(
                paired_frame,
                x="Sample",
                y=["Manual seconds", "AI end-to-end seconds"],
                barmode="group",
                color_discrete_sequence=["#94A3B8", "#0D9488"],
            )
        st.plotly_chart(
            style_figure(chart, height=310),
            use_container_width=True,
        )
        st.dataframe(
            paired_frame[
                [
                    "Sample",
                    "Manual seconds",
                    "AI end-to-end seconds",
                    "Time saved seconds",
                    "saved_percent",
                ]
            ].rename(columns={"saved_percent": "Time saved (%)"}),
            hide_index=True,
            use_container_width=True,
        )
    else:
        st.info("No completed manual/AI benchmark pairs yet. No savings are estimated.")

    accuracy_values = []
    for run in runs:
        if (
            run.get("processing_method") != "ai_assisted"
            or run.get("status") not in {"review_required", "completed"}
            or run.get("raw_extraction") is None
        ):
            continue
        sample_label = str(run["sample_document_reference"]).replace(".pdf", "")
        attempt_label = f"{sample_label} · {str(run['run_id'])[:8]}"
        if run.get("raw_accuracy") is not None:
            accuracy_values.append(
                {
                    "Run attempt": attempt_label,
                    "Stage": "Raw extraction",
                    "Accuracy": float(run["raw_accuracy"]) * 100,
                }
            )
        if run.get("status") == "completed" and run.get("final_accuracy") is not None:
            accuracy_values.append(
                {
                    "Run attempt": attempt_label,
                    "Stage": "Final approved",
                    "Accuracy": float(run["final_accuracy"]) * 100,
                }
            )
    if accuracy_values:
        st.markdown("##### Field accuracy by extraction attempt")
        chart = px.bar(
                pd.DataFrame(accuracy_values),
                x="Run attempt",
                y="Accuracy",
                color="Stage",
                barmode="group",
                range_y=[0, 100],
                color_discrete_sequence=["#94A3B8", "#0D9488"],
            )
        st.plotly_chart(
            style_figure(chart, height=280),
            use_container_width=True,
        )
        st.caption(
            "Raw bars include every saved extraction output, including review-required runs; "
            "each repeat is shown separately. Final bars include completed approved runs only. "
            "Failed attempts without a saved extraction are excluded. Denominators count correct, "
            "incorrect, and missing expected fields. Fictional samples are not production accuracy."
        )

def _render_business_impact() -> None:
    runs = list_benchmark_runs()
    summary = summarize_benchmarks(runs)
    render_section_header(
        "Measured results",
        "Only valid, explicitly paired manual and AI-assisted runs are included.",
    )
    if summary["average_time_saved_seconds"] is None:
        st.info("No valid benchmark pair is available. Measured savings and projections are withheld.")
    else:
        percent = summary["average_time_saved_percent"]
        render_kpis(
            [
                (
                    "Average measured time saved / order",
                    _duration_label(summary["average_time_saved_seconds"]),
                    None,
                ),
                (
                    "Average measured time reduction",
                    f"{percent:.2f}%" if percent is not None else "Not measured",
                    None,
                ),
                ("Valid benchmark pairs", str(summary["paired_run_count"]), None),
            ],
            columns=3,
        )
        st.caption(
            "Results use fictional bundled sample documents. They are measured benchmark "
            "outcomes, not operational savings or a production forecast."
        )
        st.markdown("#### Productivity scenario")
        st.caption("Editable assumptions below produce projections, not measured outcomes.")
        assumption_columns = st.columns(3)
        with assumption_columns[0]:
            documents_per_day = st.number_input(
                "Purchase orders per day",
                min_value=0.0,
                value=0.0,
                step=1.0,
                key="benchmark_projection_documents_per_day",
            )
        with assumption_columns[1]:
            working_days = st.number_input(
                "Working days per month",
                min_value=0,
                max_value=31,
                value=0,
                step=1,
                key="benchmark_projection_working_days",
            )
        with assumption_columns[2]:
            hourly_cost = st.number_input(
                "Employee hourly cost (INR)",
                min_value=0.0,
                value=0.0,
                step=50.0,
                key="benchmark_projection_hourly_cost",
            )
        try:
            impact = calculate_business_impact(
                summary["average_time_saved_seconds"],
                documents_per_day=documents_per_day,
                working_days_per_month=int(working_days),
                employee_hourly_cost_inr=hourly_cost,
            )
        except ValueError as exc:
            st.error(str(exc))
        else:
            render_kpis(
                [
                    ("Projected hours / month", f"{impact.monthly_hours_saved:.2f}", None),
                    ("Projected hours / year", f"{impact.annual_hours_saved:.2f}", None),
                    (
                        "Projected staff-time value / month",
                        f"INR {impact.monthly_staff_time_value_inr:,.2f}",
                        None,
                    ),
                ],
                columns=3,
            )

    hardware = st.text_input(
        "Optional hardware description",
        key="benchmark_hardware_description",
        placeholder="For example: Windows laptop, CPU, available memory",
    )
    if runs:
        st.download_button(
            "Download performance report",
            data=create_benchmark_report_workbook(
                runs,
                hardware_description=hardware,
                pairings=list_benchmark_pairings(),
            ),
            file_name="docuflow_performance_report.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key="benchmark_report_download",
        )


def render() -> None:
    st.caption(
        "Operational records, fictional benchmark results, and scenario projections are "
        "reported separately."
    )
    operations_tab, benchmark_tab, impact_tab = st.tabs(
        ["Operations", "Benchmark Lab", "Business Impact"]
    )
    with operations_tab:
        _render_operational_metrics()
    with benchmark_tab:
        _render_benchmark_summary()
        render_benchmark_workflows()
    with impact_tab:
        _render_business_impact()
