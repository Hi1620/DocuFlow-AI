from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

from modules.database import DocumentStoreError, get_document, list_documents
from modules.excel_export import ExportNotAllowedError, create_excel_workbook
from views.ui import render_empty_state, render_section_header, render_status_badge


_EXPORT_CACHE_KEY = "history_excel_workbook"
_SELECTED_WIDGET_KEY = "history_selected_document_selector"
_PAGE_SIZE = 50
_PAGE_KEY = "history_page_number"
_FILTER_KEY = "history_filter_signature"


def _queue_resume(document_id: str) -> None:
    st.session_state["review_pending_resume_document_id"] = document_id
    st.session_state["pending_navigation"] = "Upload Document"


def _date_filter(
    documents: pd.DataFrame,
    selected_range: tuple[Any, ...] | list[Any] | None,
) -> pd.DataFrame:
    if not selected_range or documents.empty:
        return documents
    if len(selected_range) != 2:
        return documents
    start_date, end_date = selected_range
    processed_at = pd.to_datetime(documents["processed_at"], errors="coerce", utc=True)
    processed_dates = processed_at.dt.date
    return documents.loc[
        (processed_dates >= start_date) & (processed_dates <= end_date)
    ]


def _filter_documents(
    documents: pd.DataFrame,
    *,
    search: str,
    status_filter: str,
    selected_range: tuple[Any, ...] | list[Any] | None,
    sort_order: str,
) -> pd.DataFrame:
    filtered = documents.copy()
    if search:
        mask = filtered.astype(str).apply(
            lambda column: column.str.contains(search, case=False, na=False)
        ).any(axis=1)
        filtered = filtered[mask]
    if status_filter != "All statuses":
        filtered = filtered[filtered["status"] == status_filter]
    filtered = _date_filter(filtered, selected_range)
    if sort_order == "Oldest first":
        filtered = filtered.sort_values("processed_at", ascending=True)
    elif sort_order == "PO number":
        filtered = filtered.sort_values("purchase_order_number", ascending=True)
    else:
        filtered = filtered.sort_values("processed_at", ascending=False)
    return filtered


def _filename(document_name: str, po_number: str | None = None) -> str:
    source = po_number or Path(document_name).stem
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", source).strip("._")
    return f"{stem or 'purchase-order'}_approved.xlsx"


def _render_document_details(document: dict[str, Any]) -> None:
    st.markdown("#### Selected purchase order")
    details = st.columns(4)
    details[0].metric("PO number", document.get("purchase_order_number") or "Not provided")
    details[1].metric("Buyer", document.get("customer") or "Not provided")
    details[2].metric("Supplier", document.get("supplier_name") or "Not provided")
    with details[3]:
        st.caption("Status")
        render_status_badge(document.get("status"))
    st.caption(
        f"File: {document.get('document_name')} · Revision {document.get('revision_number', 1)} · "
        f"Processed {document.get('processed_at')}"
    )
    if document.get("parent_document_id"):
        st.caption("This purchase order was explicitly recorded as a revised version.")
    st.info(
        "The original PDF is not stored. Re-upload it if you need to continue review "
        "or view the document preview."
    )

    revision = document.get("current_revision")
    if isinstance(revision, dict):
        reviewed = revision.get("reviewed_data") or {}
        with st.expander("Purchase order details", expanded=True):
            st.dataframe(
                [
                    {"Field": label, "Value": reviewed.get(field) or "Not provided"}
                    for label, field in (
                        ("Purchase order number", "purchase_order_number"),
                        ("Purchase order date", "purchase_order_date"),
                        ("Buyer / customer", "buyer_customer_name"),
                        ("Supplier", "supplier_name"),
                        ("Currency", "currency"),
                        ("Delivery date", "delivery_date"),
                        ("Delivery address", "delivery_address"),
                        ("Payment terms", "payment_terms"),
                        ("Subtotal", "subtotal"),
                        ("Discount", "discount"),
                        ("Tax", "tax"),
                        ("Shipping charges", "shipping_charges"),
                        ("Grand total", "grand_total"),
                    )
                ],
                hide_index=True,
                use_container_width=True,
            )
            st.markdown("**Product line items**")
            st.dataframe(
                reviewed.get("line_items") or [],
                hide_index=True,
                use_container_width=True,
            )
        with st.expander("Revision history"):
            st.dataframe(
                [
                    {
                        "Revision": item["revision_number"],
                        "Status": item["status"],
                        "Created": item["created_at"],
                        "Approved": item["approved_at"],
                    }
                    for item in document.get("revisions", [])
                ],
                hide_index=True,
                use_container_width=True,
            )

    corrections = document.get("corrections") or []
    with st.expander(f"Correction history · {len(corrections)} change(s)"):
        if corrections:
            st.dataframe(
                [
                    {
                        "Revision": next(
                            (
                                revision_item["revision_number"]
                                for revision_item in document.get("revisions", [])
                                if revision_item["revision_id"] == item["revision_id"]
                            ),
                            "—",
                        ),
                        "Field": item.get("field_name"),
                        "Product line": item.get("line_index"),
                        "Previous value": item.get("original_value"),
                        "Corrected value": item.get("corrected_value"),
                        "Changed at": item.get("corrected_at"),
                    }
                    for item in corrections
                ],
                hide_index=True,
                use_container_width=True,
            )
        else:
            st.caption("No corrections have been recorded for this purchase order.")

    with st.expander("Activity history"):
        activities = document.get("activities") or []
        if activities:
            st.dataframe(
                [
                    {
                        "Activity": item.get("summary"),
                        "Type": item.get("event_type"),
                        "When": item.get("occurred_at"),
                        "Details": ", ".join(
                            f"{key}: {value}"
                            for key, value in (item.get("details") or {}).items()
                        ),
                    }
                    for item in activities
                ],
                hide_index=True,
                use_container_width=True,
            )
        else:
            st.caption("No activity has been recorded.")


def render() -> None:
    render_section_header("Purchase order register")
    st.caption(
        "Search, filter, inspect correction history, resume reviews, and export approved workbooks."
    )

    documents = list_documents()
    search_column, status_column, date_column = st.columns([2, 1, 2])
    with search_column:
        search = st.text_input(
            "Search documents",
            placeholder="Search by name, PO number, buyer, or supplier",
        )
    with status_column:
        status_filter = st.selectbox(
            "Status",
            ["All statuses", "Needs Review", "Approved", "Rejected"],
        )
    with date_column:
        valid_dates = pd.to_datetime(
            documents["processed_at"], errors="coerce", utc=True
        ).dropna()
        if valid_dates.empty:
            selected_range = st.date_input("Processing date range", value=())
        else:
            selected_range = st.date_input(
                "Processing date range",
                value=(valid_dates.min().date(), valid_dates.max().date()),
            )

    sort_order = st.selectbox("Sort by", ["Newest first", "Oldest first", "PO number"])
    filtered = _filter_documents(
        documents,
        search=search,
        status_filter=status_filter,
        selected_range=selected_range,
        sort_order=sort_order,
    )

    selected_range_key = tuple(str(value) for value in selected_range) if selected_range else ()
    filter_signature = (search, status_filter, selected_range_key, sort_order)
    if st.session_state.get(_FILTER_KEY) != filter_signature:
        st.session_state[_FILTER_KEY] = filter_signature
        st.session_state[_PAGE_KEY] = 0
        st.session_state.pop(_SELECTED_WIDGET_KEY, None)

    if filtered.empty:
        if documents.empty:
            render_empty_state(
                "No processed documents yet",
                "Saved purchase orders will appear here. No sample records are displayed.",
            )
        else:
            st.info("No purchase orders match these search and filter choices.")
        return

    page_count = max(1, (len(filtered) + _PAGE_SIZE - 1) // _PAGE_SIZE)
    page_number = min(max(int(st.session_state.get(_PAGE_KEY, 0)), 0), page_count - 1)
    st.session_state[_PAGE_KEY] = page_number
    start = page_number * _PAGE_SIZE
    visible = filtered.iloc[start : start + _PAGE_SIZE]
    visible_table = visible.copy()
    visible_table["processed_at"] = pd.to_datetime(
        visible_table["processed_at"], errors="coerce"
    ).dt.strftime("%Y-%m-%d")
    st.caption(
        f"Showing {start + 1}–{min(start + len(visible), len(filtered))} of "
        f"{len(filtered)} matching · {len(documents)} total"
    )
    st.dataframe(
        visible_table[
            [
                "purchase_order_number",
                "customer",
                "supplier_name",
                "processed_at",
                "currency",
                "grand_total",
                "status",
            ]
        ].rename(
            columns={
                "purchase_order_number": "PO number",
                "customer": "Buyer / customer",
                "supplier_name": "Supplier",
                "processed_at": "Processing date",
                "currency": "Currency",
                "grand_total": "Grand total",
                "status": "Status",
            }
        ),
        hide_index=True,
        use_container_width=True,
        column_config={
            "PO number": st.column_config.TextColumn("PO number"),
            "Buyer / customer": st.column_config.TextColumn("Buyer"),
            "Supplier": st.column_config.TextColumn("Supplier"),
            "Processing date": st.column_config.TextColumn("Date"),
            "Currency": st.column_config.TextColumn("Currency", width="small"),
            "Grand total": st.column_config.NumberColumn("Amount", format="%.2f"),
            "Status": st.column_config.TextColumn("Status", width="small"),
        },
    )

    if page_count > 1:
        previous, page_label, next_column = st.columns([1, 3, 1])
        with previous:
            if st.button(
                "Previous",
                disabled=page_number == 0,
                key="history_previous_page",
                use_container_width=True,
            ):
                st.session_state.pop(_SELECTED_WIDGET_KEY, None)
                st.session_state[_PAGE_KEY] = page_number - 1
                st.rerun()
        with page_label:
            st.caption(f"Page {page_number + 1} of {page_count}")
        with next_column:
            if st.button(
                "Next",
                disabled=page_number >= page_count - 1,
                key="history_next_page",
                use_container_width=True,
            ):
                st.session_state.pop(_SELECTED_WIDGET_KEY, None)
                st.session_state[_PAGE_KEY] = page_number + 1
                st.rerun()

    options = visible["document_id"].astype(str).tolist()
    requested_id = st.session_state.pop("history_selected_document_id", None)
    if requested_id in options:
        st.session_state[_SELECTED_WIDGET_KEY] = requested_id
    selected_id = st.selectbox(
        "Select a purchase order for actions",
        options,
        key=_SELECTED_WIDGET_KEY,
        format_func=lambda value: next(
            (
                f"{row.document_name} · {row.purchase_order_number or 'No PO number'} · {row.status}"
                for row in visible.itertuples()
                if row.document_id == value
            ),
            value,
        ),
    )
    document = get_document(str(selected_id))
    if document is None:
        st.error("This purchase order could not be loaded from local storage.")
        return

    _render_document_details(document)
    actions = st.columns(2)
    with actions[0]:
        if document.get("status") == "Needs Review":
            st.button(
                "Continue review",
                type="primary",
                on_click=_queue_resume,
                args=(str(selected_id),),
                help="Re-upload the source PDF to continue this saved review.",
            )
    with actions[1]:
        if document.get("status") == "Approved":
            revision = document.get("current_revision")
            revision_id = revision.get("revision_id") if isinstance(revision, dict) else None
            cached = st.session_state.get(_EXPORT_CACHE_KEY)
            if not (
                isinstance(cached, dict)
                and cached.get("document_id") == selected_id
                and cached.get("revision_id") == revision_id
            ):
                try:
                    workbook = create_excel_workbook(str(selected_id))
                except (ExportNotAllowedError, DocumentStoreError) as exc:
                    st.error(str(exc))
                    cached = None
                else:
                    cached = {
                        "document_id": selected_id,
                        "revision_id": revision_id,
                        "bytes": workbook,
                        "filename": _filename(
                            str(document["document_name"]),
                            document.get("purchase_order_number"),
                        ),
                    }
                    st.session_state[_EXPORT_CACHE_KEY] = cached
            if isinstance(cached, dict):
                st.download_button(
                    "Download Excel",
                    data=cached["bytes"],
                    file_name=cached["filename"],
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    type="primary",
                )
                st.caption("Workbook generation is recorded; download activity is not tracked.")
