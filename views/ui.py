from __future__ import annotations

from html import escape
from typing import Any

import pandas as pd
import streamlit as st


PAGE_TITLES = {
    "Overview": "Dashboard",
    "Upload Document": "New purchase order",
    "Document History": "All documents",
    "Business Reports": "Business analytics",
    "Help & Support": "Help center",
}


def render_page_header(page: str) -> None:
    title = PAGE_TITLES.get(page, page)
    breadcrumb = "WORKSPACE" if page != "Help & Support" else "RESOURCES"
    left, help_column, workspace = st.columns([5, 1.1, 1.35], vertical_alignment="center")
    with left:
        st.markdown(
            f'<div class="page-breadcrumb">{escape(breadcrumb)} '
            f'<span>/</span> {escape(title)}</div>'
            f'<div class="page-title">{escape(title)}</div>',
            unsafe_allow_html=True,
        )
    with help_column:
        if page != "Help & Support" and st.button(
            "Help center",
            icon=":material/help_outline:",
            key="global_help_shortcut",
            use_container_width=True,
        ):
            st.session_state["pending_navigation"] = "Help & Support"
            st.rerun()
    with workspace:
        st.markdown(
            '<div class="workspace-pill"><span class="status-dot online"></span>'
            '<span>LOCAL WORKSPACE</span></div>',
            unsafe_allow_html=True,
        )


def render_page_intro(eyebrow: str, title: str, description: str | None = None) -> None:
    st.markdown(
        f'<div class="page-intro"><div class="eyebrow">{escape(eyebrow)}</div>'
        f'<h1>{escape(title)}</h1></div>',
        unsafe_allow_html=True,
    )
    if description:
        st.caption(description)


def render_section_header(title: str, caption: str | None = None) -> None:
    st.markdown(
        f'<div class="section-title">{escape(title)}</div>',
        unsafe_allow_html=True,
    )
    if caption:
        st.caption(caption)


def render_kpis(
    metrics: list[tuple[str, str, str | None]],
    *,
    columns: int = 4,
) -> None:
    if not metrics:
        return
    with st.container():
        metric_columns = st.columns(min(columns, len(metrics)))
        for index, (label, value, delta) in enumerate(metrics):
            with metric_columns[index % len(metric_columns)]:
                st.metric(label, value, delta=delta, border=True)


def render_empty_state(title: str, message: str) -> None:
    st.markdown(
        f'<div class="empty-state"><span class="empty-state-icon">'
        '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true">'
        '<path d="M4 5.5h16v13H4zM4 13h4l1.5 2h5L16 13h4" '
        'stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/>'
        '</svg></span>'
        f'<div><strong>{escape(title)}</strong><p>{escape(message)}</p></div></div>',
        unsafe_allow_html=True,
    )


def render_status_badge(status: object) -> None:
    text = str(status or "Unknown")
    normalized = text.casefold().replace(" ", "-")
    known = {"approved", "rejected", "needs-review"}
    tone = normalized if normalized in known else "neutral"
    st.markdown(
        f'<span class="status-badge status-{tone}">{escape(text)}</span>',
        unsafe_allow_html=True,
    )


def render_table(
    frame: pd.DataFrame,
    *,
    column_config: dict[str, Any] | None = None,
    height: int | None = None,
    key: str | None = None,
) -> None:
    st.dataframe(
        frame,
        hide_index=True,
        use_container_width=True,
        height=height,
        column_config=column_config,
        key=key,
    )


def style_figure(figure: Any, *, height: int = 260) -> Any:
    figure.update_layout(
        template="plotly_white",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font={"family": "Inter, Segoe UI, sans-serif", "color": "#64748B", "size": 11},
        height=height,
        margin={"l": 8, "r": 8, "t": 16, "b": 8},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "x": 0},
        xaxis={"showgrid": False, "linecolor": "#E2E8F0", "automargin": True},
        yaxis={"gridcolor": "#EEF2F6", "zerolinecolor": "#E2E8F0", "automargin": True},
    )
    return figure

