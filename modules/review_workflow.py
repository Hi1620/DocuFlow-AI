"""Pure helpers for the in-session human review workflow."""

from __future__ import annotations

from copy import deepcopy
from decimal import Decimal, InvalidOperation
from collections.abc import Mapping, Sequence
from typing import Any

from modules.ai_engine import PurchaseOrder
from modules.validator import ValidationResult

_NUMERIC_FIELDS = {
    "quantity",
    "unit_price",
    "line_amount",
    "subtotal",
    "discount",
    "tax",
    "shipping_charges",
    "grand_total",
}
_LINE_ITEM_FIELDS = (
    "item_number",
    "product_description",
    "quantity",
    "unit_of_measurement",
    "unit_price",
    "line_amount",
)


def _edit_value(value: object) -> str:
    return "" if value is None else str(value)


def purchase_order_for_review(purchase_order: PurchaseOrder) -> dict[str, Any]:
    """Create editable values without changing the original extracted model."""
    data = purchase_order.model_dump(mode="python")
    editable = {
        key: _edit_value(value)
        for key, value in data.items()
        if key != "line_items"
    }
    editable["line_items"] = [
        {
            "item_number": _edit_value(item.get("item_number")),
            "product_description": _edit_value(item.get("product_name")),
            "quantity": _edit_value(item.get("quantity")),
            "unit_of_measurement": _edit_value(item.get("unit_of_measurement")),
            "unit_price": _edit_value(item.get("unit_price")),
            "line_amount": _edit_value(item.get("line_amount")),
        }
        for item in (data.get("line_items") or [])
    ]
    return editable


def _comparison_value(value: object, field_name: str) -> object:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if field_name in _NUMERIC_FIELDS:
        try:
            return Decimal(str(value).strip()).normalize()
        except (InvalidOperation, ValueError):
            return str(value).strip()
    if isinstance(value, str):
        return value.strip()
    return value


def _values_equal(left: object, right: object, field_name: str) -> bool:
    return _comparison_value(left, field_name) == _comparison_value(right, field_name)


def record_corrections(
    original: dict[str, Any],
    previous: dict[str, Any],
    updated: dict[str, Any],
    history: list[dict[str, Any]],
    timestamp: str,
) -> list[dict[str, Any]]:
    """Append changed fields with their original AI value and the new value."""
    updated_history = deepcopy(history)
    for field_name, new_value in updated.items():
        if field_name == "line_items":
            continue
        old_value = previous.get(field_name)
        if _values_equal(old_value, new_value, field_name):
            continue
        original_value = original.get(field_name)
        if _values_equal(original_value, new_value, field_name):
            continue
        updated_history.append(
            {
                "field_name": field_name,
                "original_value": original_value,
                "corrected_value": new_value,
                "timestamp": timestamp,
                "line_number": None,
            }
        )

    original_items = original.get("line_items", [])
    previous_items = previous.get("line_items", [])
    updated_items = updated.get("line_items", [])
    for index in range(max(len(previous_items), len(updated_items))):
        old_item = previous_items[index] if index < len(previous_items) else None
        new_item = updated_items[index] if index < len(updated_items) else None
        source_item = original_items[index] if index < len(original_items) else None
        for field_name in _LINE_ITEM_FIELDS:
            old_value = old_item.get(field_name) if isinstance(old_item, dict) else None
            new_value = new_item.get(field_name) if isinstance(new_item, dict) else None
            source_value = source_item.get(field_name) if isinstance(source_item, dict) else None
            if _values_equal(old_value, new_value, field_name):
                continue
            if _values_equal(source_value, new_value, field_name):
                continue
            updated_history.append(
                {
                    "field_name": field_name,
                    "original_value": source_value,
                    "corrected_value": new_value,
                    "timestamp": timestamp,
                    "line_number": index + 1,
                }
            )
    return updated_history


def add_product_line(review_data: dict[str, Any]) -> dict[str, Any]:
    updated = deepcopy(review_data)
    updated.setdefault("line_items", []).append({field: "" for field in _LINE_ITEM_FIELDS})
    return updated


def remove_product_line(review_data: dict[str, Any], index: int) -> dict[str, Any]:
    updated = deepcopy(review_data)
    items = updated.setdefault("line_items", [])
    if 0 <= index < len(items):
        items.pop(index)
    return updated


def can_approve(
    validation: ValidationResult,
    *,
    employee_confirmed: bool,
    warnings_acknowledged: bool,
) -> bool:
    return (
        not validation.errors
        and (not validation.warnings or warnings_acknowledged)
        and employee_confirmed
    )


def approval_matches(approval: dict[str, Any] | None, review_data: dict[str, Any]) -> bool:
    return bool(approval is not None and approval.get("data") == review_data)


def create_approval(
    review_data: dict[str, Any],
    *,
    approved_at: str,
    validation: ValidationResult,
    employee_confirmed: bool,
    warnings_acknowledged: bool,
) -> dict[str, Any]:
    if not can_approve(
        validation,
        employee_confirmed=employee_confirmed,
        warnings_acknowledged=warnings_acknowledged,
    ):
        raise ValueError("This purchase order has not met the approval requirements.")
    return {"data": deepcopy(review_data), "approved_at": approved_at}


def reset_review_data(original: dict[str, Any]) -> dict[str, Any]:
    return deepcopy(original)


def session_document_records(session_documents: object) -> list[dict[str, object]]:
    """Project in-memory review records into the shared history/report shape."""
    if not isinstance(session_documents, Sequence) or isinstance(
        session_documents, (str, bytes)
    ):
        return []
    records: list[dict[str, object]] = []
    for item in session_documents:
        if not isinstance(item, Mapping):
            continue
        records.append(
            {
                "document_name": item.get("document_name", "Purchase order PDF"),
                "purchase_order_number": item.get("purchase_order_number", ""),
                "customer": item.get("buyer_customer_name", ""),
                "processed_at": item.get("processed_at", ""),
                "status": item.get("status", "Needs review"),
                "ai_seconds": item.get("ai_seconds"),
                "correction_count": item.get("correction_count", 0),
            }
        )
    return records
