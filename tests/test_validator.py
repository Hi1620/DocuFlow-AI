from modules.validator import validate_purchase_order


def test_valid_purchase_order_has_no_issues() -> None:
    assert validate_purchase_order(
        {
            "purchase_order_number": "PO-1001",
            "customer": "Example Trading",
            "order_date": "2026-12-09",
        }
    ) == []


def test_missing_fields_and_non_iso_date_are_reported() -> None:
    issues = validate_purchase_order(
        {
            "purchase_order_number": "",
            "customer": "Example Trading",
            "order_date": "09/12/2026",
        }
    )

    assert "Purchase order number is required." in issues
    assert "Order date must use YYYY-MM-DD format." in issues


def test_compact_iso_date_is_rejected_when_hyphens_are_missing() -> None:
    issues = validate_purchase_order(
        {
            "purchase_order_number": "PO-1001",
            "customer": "Example Trading",
            "order_date": "20261209",
        }
    )

    assert "Order date must use YYYY-MM-DD format." in issues
