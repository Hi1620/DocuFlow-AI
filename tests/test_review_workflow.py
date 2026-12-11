from copy import deepcopy

import pytest

from modules.ai_engine import parse_extraction_response
from modules.review_workflow import (
    add_product_line,
    approval_matches,
    can_approve,
    create_approval,
    purchase_order_for_review,
    record_corrections,
    remove_product_line,
    reset_review_data,
)
from modules.validator import validate_order


def valid_purchase_order():
    return parse_extraction_response(
        """
        {
          "purchase_order_number": "PO-1001",
          "purchase_order_date": "2026-04-12",
          "buyer_customer_name": "Northstar Outfitters",
          "supplier_name": "Alder and Pine Export Ltd",
          "currency": "EUR",
          "line_items": [{
            "item_number": "1",
            "product_name": "Linen runner",
            "quantity": 2,
            "unit_of_measurement": "pcs",
            "unit_price": 10,
            "line_amount": 20
          }],
          "subtotal": 20,
          "discount": 0,
          "tax": 1,
          "shipping_charges": 0,
          "grand_total": 21
        }
        """
    )


def test_review_values_are_editable_copies_and_keep_source_unchanged() -> None:
    source = valid_purchase_order()
    review = purchase_order_for_review(source)
    review["purchase_order_number"] = "PO-CORRECTED"

    assert source.purchase_order_number == "PO-1001"
    assert review["purchase_order_number"] == "PO-CORRECTED"
    assert review["line_items"][0]["product_description"] == "Linen runner"


def test_correction_history_keeps_original_value_and_product_line_reference() -> None:
    original = purchase_order_for_review(valid_purchase_order())
    changed = deepcopy(original)
    changed["purchase_order_number"] = "PO-1002"
    changed["line_items"][0]["quantity"] = "3"

    history = record_corrections(
        original,
        original,
        changed,
        [],
        "2026-12-09T12:00:00+00:00",
    )

    assert len(history) == 2
    assert history[0] == {
        "field_name": "purchase_order_number",
        "original_value": "PO-1001",
        "corrected_value": "PO-1002",
        "timestamp": "2026-12-09T12:00:00+00:00",
        "line_number": None,
    }
    assert history[1]["field_name"] == "quantity"
    assert history[1]["original_value"] == "2.0"
    assert history[1]["corrected_value"] == "3"
    assert history[1]["line_number"] == 1


def test_product_lines_can_be_added_removed_and_reset() -> None:
    original = purchase_order_for_review(valid_purchase_order())
    expanded = add_product_line(original)
    assert len(expanded["line_items"]) == 2
    assert expanded["line_items"][1]["product_description"] == ""

    reduced = remove_product_line(expanded, 0)
    assert len(reduced["line_items"]) == 1
    assert reduced["line_items"][0]["product_description"] == ""
    assert len(original["line_items"]) == 1

    reset = reset_review_data(expanded)
    reset["line_items"].clear()
    assert len(expanded["line_items"]) == 2


def test_approval_requires_valid_data_confirmation_and_warning_acknowledgement() -> None:
    review = purchase_order_for_review(valid_purchase_order())
    validation = validate_order(review)
    assert can_approve(
        validation,
        employee_confirmed=True,
        warnings_acknowledged=True,
    )
    assert not can_approve(
        validation,
        employee_confirmed=False,
        warnings_acknowledged=True,
    )

    warning_data = deepcopy(review)
    warning_data["purchase_order_date"] = "04/05/2026"
    warning_validation = validate_order(warning_data)
    assert not can_approve(
        warning_validation,
        employee_confirmed=True,
        warnings_acknowledged=False,
    )
    assert can_approve(
        warning_validation,
        employee_confirmed=True,
        warnings_acknowledged=True,
    )

    blocking_data = deepcopy(review)
    blocking_data["grand_total"] = ""
    blocking_validation = validate_order(blocking_data)
    assert not can_approve(
        blocking_validation,
        employee_confirmed=True,
        warnings_acknowledged=True,
    )
    with pytest.raises(ValueError):
        create_approval(
            blocking_data,
            approved_at="now",
            validation=blocking_validation,
            employee_confirmed=True,
            warnings_acknowledged=True,
        )


def test_approved_snapshot_no_longer_matches_after_a_later_edit() -> None:
    review = purchase_order_for_review(valid_purchase_order())
    validation = validate_order(review)
    approval = create_approval(
        review,
        approved_at="2026-12-09T12:00:00+00:00",
        validation=validation,
        employee_confirmed=True,
        warnings_acknowledged=True,
    )
    assert approval_matches(approval, review)

    edited = deepcopy(review)
    edited["buyer_customer_name"] = "Corrected Buyer"
    assert not approval_matches(approval, edited)
