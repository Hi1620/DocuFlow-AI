from datetime import date

import pandas as pd

from views.history import _filter_documents


def test_history_search_status_date_and_sort_filters_use_record_values() -> None:
    documents = pd.DataFrame(
        [
            {
                "document_id": "new",
                "document_name": "Northwind_PO-2.pdf",
                "purchase_order_number": "PO-2",
                "customer": "Fictional Outfitters",
                "supplier_name": "Example Goods",
                "processed_at": "2026-12-08T10:00:00+00:00",
                "status": "Approved",
            },
            {
                "document_id": "old",
                "document_name": "South_PO-1.pdf",
                "purchase_order_number": "PO-1",
                "customer": "Fictional Retail",
                "supplier_name": "Sample Supplier",
                "processed_at": "2026-12-01T10:00:00+00:00",
                "status": "Needs Review",
            },
            {
                "document_id": "other",
                "document_name": "West_PO-3.pdf",
                "purchase_order_number": "PO-3",
                "customer": "Fictional Outfitters",
                "supplier_name": "Other Supplier",
                "processed_at": "2026-11-30T10:00:00+00:00",
                "status": "Rejected",
            },
        ]
    )

    filtered = _filter_documents(
        documents,
        search="outfitters",
        status_filter="Approved",
        selected_range=(date(2026, 12, 1), date(2026, 12, 9)),
        sort_order="Newest first",
    )

    assert filtered["document_id"].tolist() == ["new"]


def test_history_can_search_filename_and_sort_oldest_first() -> None:
    documents = pd.DataFrame(
        [
            {
                "document_id": "new",
                "document_name": "Fictional_New.pdf",
                "purchase_order_number": "PO-2",
                "customer": "Buyer",
                "supplier_name": "Supplier",
                "processed_at": "2026-12-08T10:00:00+00:00",
                "status": "Needs Review",
            },
            {
                "document_id": "old",
                "document_name": "Fictional_Old.pdf",
                "purchase_order_number": "PO-1",
                "customer": "Buyer",
                "supplier_name": "Supplier",
                "processed_at": "2026-12-01T10:00:00+00:00",
                "status": "Needs Review",
            },
        ]
    )

    filtered = _filter_documents(
        documents,
        search="fictional",
        status_filter="All statuses",
        selected_range=(),
        sort_order="Oldest first",
    )

    assert filtered["document_id"].tolist() == ["old", "new"]
