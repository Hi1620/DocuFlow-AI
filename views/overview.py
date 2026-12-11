from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from modules.database import get_metrics, list_documents
from views.ui import render_empty_state, render_kpis, render_section_header, style_figure


def _navigate(destination: str) -> None:
    st.session_state["pending_navigation"] = destination


def _render_activity(documents: pd.DataFrame) -> None:
    render_section_header("Processing activity", "Saved document records by processing date")
    if documents.empty:
        render_empty_state(
            "No processing activity yet",
            "Processed purchase orders will appear here. No sample activity is shown.",
        )
        return
    activity = documents.copy()
    activity["Date"] = pd.to_datetime(activity["processed_at"], errors="coerce").dt.strftime(
        "%Y-%m-%d"
    )
    activity = activity.dropna(subset=["Date"])
    if activity.empty:
        render_empty_state("Dates unavailable", "Saved records do not contain usable processing dates.")
        return
    activity = (
        activity.groupby("Date", as_index=False)
        .size()
        .rename(columns={"size": "Documents"})
        .sort_values("Date")
    )
    chart = px.bar(
        activity,
        x="Date",
        y="Documents",
        color_discrete_sequence=["#0D9488"],
    )
    chart.update_xaxes(type="category")
    chart.update_traces(marker_line_width=0, hovertemplate="%{x}<br>%{y} documents<extra></extra>")
    st.plotly_chart(
        style_figure(chart, height=235),
        use_container_width=True,
        config={"displayModeBar": False},
    )


def _render_status_breakdown(documents: pd.DataFrame) -> None:
    render_section_header("Approval status")
    if documents.empty:
        render_empty_state(
            "No status records",
            "Status distribution will appear after purchase orders are saved.",
        )
        return
    counts = (
        documents["status"]
        .fillna("Unknown")
        .value_counts()
        .rename_axis("Status")
        .reset_index(name="Documents")
    )
    colors = {
        "Approved": "#15803D",
        "Needs Review": "#B45309",
        "Rejected": "#B91C1C",
    }
    chart = px.bar(
        counts,
        x="Documents",
        y="Status",
        orientation="h",
        color="Status",
        color_discrete_map=colors,
        category_orders={"Status": counts["Status"].tolist()[::-1]},
    )
    chart.update_layout(showlegend=False)
    st.plotly_chart(
        style_figure(chart, height=220),
        use_container_width=True,
        config={"displayModeBar": False},
    )


def _render_recent_documents(documents: pd.DataFrame) -> None:
    render_section_header("Recent purchase orders")
    if documents.empty:
        render_empty_state(
            "Your documents will appear here",
            "Add a purchase order to begin. Operational records are never populated with examples.",
        )
        return
    recent = documents.head(8).copy()
    recent["processed_at"] = pd.to_datetime(
        recent["processed_at"], errors="coerce"
    ).dt.strftime("%Y-%m-%d")
    recent = recent[
        [
            "purchase_order_number",
            "customer",
            "supplier_name",
            "processed_at",
            "grand_total",
            "currency",
            "status",
        ]
    ].rename(
        columns={
            "purchase_order_number": "PO number",
            "customer": "Buyer",
            "supplier_name": "Supplier",
            "processed_at": "Date",
            "grand_total": "Amount",
            "currency": "Currency",
            "status": "Status",
        }
    )
    st.dataframe(
        recent,
        hide_index=True,
        use_container_width=True,
        column_config={
            "PO number": st.column_config.TextColumn("PO number"),
            "Buyer": st.column_config.TextColumn("Buyer"),
            "Supplier": st.column_config.TextColumn("Supplier"),
            "Date": st.column_config.TextColumn("Date"),
            "Amount": st.column_config.NumberColumn("Amount", format="%.2f"),
            "Currency": st.column_config.TextColumn("Currency", width="small"),
            "Status": st.column_config.TextColumn("Status", width="small"),
        },
    )
    if st.button("View all documents", icon=":material/arrow_forward:", key="dashboard_view_all"):
        _navigate("Document History")


def render() -> None:
    documents = list_documents()
    metrics_data = get_metrics()
    render_section_header("Operations overview")
    st.caption("A live view of purchase orders saved in this local workspace.")
    if st.button(
        "New purchase order",
        type="primary",
        icon=":material/add:",
        key="dashboard_new_document",
    ):
        _navigate("Upload Document")

    render_kpis(
        [
            ("Documents processed", str(int(metrics_data.get("documents_processed") or 0)), None),
            ("Needs review", str(int(metrics_data.get("needs_review") or 0)), None),
            ("Approved", str(int(metrics_data.get("approved_documents") or 0)), None),
            ("Rejected", str(int(metrics_data.get("rejected_documents") or 0)), None),
        ]
    )

    chart_columns = st.columns([1.5, 1])
    with chart_columns[0]:
        _render_activity(documents)
    with chart_columns[1]:
        _render_status_breakdown(documents)

    _render_recent_documents(documents)
    render_section_header("Quick actions")
    actions = st.columns(3)
    with actions[0]:
        if st.button("Upload document", icon=":material/upload_file:", use_container_width=True):
            _navigate("Upload Document")
    with actions[1]:
        if st.button("Open document history", icon=":material/folder_open:", use_container_width=True):
            _navigate("Document History")
    with actions[2]:
        if st.button("View business analytics", icon=":material/analytics:", use_container_width=True):
            _navigate("Business Reports")
