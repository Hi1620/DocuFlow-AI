import json
from pathlib import Path

from modules.validator import find_duplicate_document, validate_order


def valid_order() -> dict[str, object]:
    return {
        "purchase_order_number": "PO-1001",
        "purchase_order_date": "2026-04-12",
        "buyer_customer_name": "Northstar Outfitters",
        "supplier_name": "Alder and Pine Export Ltd",
        "currency": "EUR",
        "delivery_date": "2026-05-10",
        "line_items": [
            {
                "item_number": "1",
                "product_description": "Linen runner",
                "quantity": "2",
                "unit_price": "10.00",
                "line_amount": "20.00",
            }
        ],
        "subtotal": "20.00",
        "discount": "0.00",
        "tax": "1.00",
        "shipping_charges": "0.00",
        "grand_total": "21.00",
    }


def test_valid_order_passes_decimal_and_financial_checks() -> None:
    result = validate_order(valid_order())

    assert result.status == "checks_passed"
    assert not result.errors
    assert not result.warnings
    assert result.checks_passed > 0


def test_missing_optional_financial_values_are_informational_not_errors() -> None:
    order = valid_order()
    order["discount"] = None
    order["tax"] = None
    order["shipping_charges"] = None

    result = validate_order(order)

    assert not result.errors
    assert any(
        "not assumed to be zero" in issue.suggested_action
        for issue in result.information
    )


def test_supplier_cannot_be_a_delivery_address() -> None:
    for supplier in (
        "Delivery Address: Bengaluru, Karnataka, India",
        "Bengaluru, Karnataka, India",
    ):
        order = valid_order()
        order["supplier_name"] = supplier
        order["delivery_address"] = "Bengaluru, Karnataka, India"

        result = validate_order(order)

        assert result.status == "blocked"
        issue = next(issue for issue in result.errors if issue.field_name == "supplier_name")
        assert "delivery address" in issue.explanation
        assert "supplier business name" in issue.explanation


def test_item_identifier_and_unit_are_never_inferred_from_description() -> None:
    order = valid_order()
    order["line_items"] = [
        {
            "item_number": "Linen runner",
            "product_description": "Linen runner",
            "quantity": "2",
            "unit_price": "10.00",
            "line_amount": "20.00",
        }
    ]

    result = validate_order(order)

    assert any(issue.field_name == "item_number" for issue in result.warnings)
    unit_issue = next(
        issue for issue in result.information
        if issue.field_name == "unit_of_measurement"
    )
    assert "Do not infer" in unit_issue.suggested_action


def test_missing_required_fields_and_numeric_values_block_approval() -> None:
    order = valid_order()
    order["buyer_customer_name"] = ""
    order["line_items"] = [
        {
            "product_description": "",
            "quantity": None,
            "unit_price": "not-a-number",
            "line_amount": None,
        }
    ]
    order["grand_total"] = None

    result = validate_order(order)

    assert result.status == "blocked"
    assert {issue.field_name for issue in result.errors} >= {
        "buyer_customer_name",
        "product_description",
        "quantity",
        "unit_price",
        "grand_total",
    }


def test_line_subtotal_and_grand_total_mismatches_are_detected() -> None:
    order = valid_order()
    order["line_items"] = [
        {
            "product_description": "Linen runner",
            "quantity": "2",
            "unit_price": "10",
            "line_amount": "19",
        }
    ]
    order["subtotal"] = "21"
    order["grand_total"] = "99"

    result = validate_order(order)

    assert {issue.field_name for issue in result.errors} >= {
        "line_amount",
        "subtotal",
        "grand_total",
    }


def test_correct_zero_discount_and_explicit_components_check_total() -> None:
    expected_path = Path(__file__).resolve().parents[1] / "sample_data" / "expected_extractions.json"
    expected = json.loads(expected_path.read_text(encoding="utf-8"))
    result = validate_order(expected["po_04_incorrect_total.pdf"])

    mismatch = [issue for issue in result.errors if issue.field_name == "grand_total"]
    assert mismatch
    assert mismatch[0].extracted_value == "199"
    assert mismatch[0].expected_value == "170.00"


def test_decimal_quantities_and_grouped_numeric_input_are_supported() -> None:
    order = valid_order()
    order["currency"] = "USD"
    order["line_items"] = [
        {
            "product_description": "Sample part",
            "quantity": "1.5",
            "unit_price": "1,000.00",
            "line_amount": "1,500.00",
        }
    ]
    order["subtotal"] = "1,500.00"
    order["discount"] = "0"
    order["tax"] = "0"
    order["shipping_charges"] = "0"
    order["grand_total"] = "1,500.00"

    result = validate_order(order)

    assert not result.errors


def test_negative_and_non_finite_amounts_are_blocking() -> None:
    order = valid_order()
    order["line_items"] = [
        {
            "product_description": "Sample part",
            "quantity": "NaN",
            "unit_price": "-1",
            "line_amount": "-2",
        }
    ]
    order["grand_total"] = "Infinity"

    result = validate_order(order)

    assert result.status == "blocked"
    assert {issue.field_name for issue in result.errors} >= {
        "quantity",
        "unit_price",
        "line_amount",
        "grand_total",
    }


def test_ambiguous_invalid_and_early_delivery_dates_are_flagged() -> None:
    ambiguous = valid_order()
    ambiguous["purchase_order_date"] = "04/05/2026"
    ambiguous_result = validate_order(ambiguous)
    assert any(
        issue.field_name == "purchase_order_date" and issue.severity == "warning"
        for issue in ambiguous_result.warnings
    )

    invalid = valid_order()
    invalid["purchase_order_date"] = "2026-02-30"
    invalid_result = validate_order(invalid)
    assert any(issue.field_name == "purchase_order_date" for issue in invalid_result.errors)

    early_delivery = valid_order()
    early_delivery["delivery_date"] = "2026-01-01"
    early_result = validate_order(early_delivery)
    assert any(issue.field_name == "delivery_date" for issue in early_result.warnings)


def test_unsupported_or_mixed_line_currencies_require_review() -> None:
    order = valid_order()
    order["currency"] = "ABC"
    order["line_items"] = [
        {
            "product_description": "Sample part",
            "quantity": "2",
            "unit_price": "10",
            "line_amount": "20",
            "currency": "USD",
        }
    ]

    result = validate_order(order)

    assert any(issue.field_name == "currency" for issue in result.warnings)


def test_session_duplicate_detection_matches_file_and_po_identity() -> None:
    documents = [
        {
            "document_id": "first",
            "document_hash": "abc",
            "purchase_order_number": "PO-1001",
            "buyer_customer_name": "Northstar Outfitters",
        }
    ]
    assert find_duplicate_document(
        document_hash="abc",
        purchase_order_number="another",
        buyer_customer_name="Other buyer",
        session_documents=documents,
        current_document_id="second",
    ).match_type == "file"
    assert find_duplicate_document(
        document_hash="different",
        purchase_order_number=" po-1001 ",
        buyer_customer_name="NORTHSTAR   OUTFITTERS",
        session_documents=documents,
        current_document_id="second",
    ).match_type == "purchase_order"
    assert find_duplicate_document(
        document_hash="abc",
        purchase_order_number="PO-1001",
        buyer_customer_name="Northstar Outfitters",
        session_documents=documents,
        current_document_id="first",
    ) is None


def test_duplicate_is_a_warning_in_the_validation_result() -> None:
    order = valid_order()
    prior = {
        "document_id": "previous",
        "document_hash": "other-hash",
        "purchase_order_number": "PO-1001",
        "buyer_customer_name": "Northstar Outfitters",
    }

    result = validate_order(
        order,
        document_hash="current-hash",
        session_documents=[prior],
        current_document_id="current",
    )

    assert any(issue.field_name == "duplicate" for issue in result.warnings)
