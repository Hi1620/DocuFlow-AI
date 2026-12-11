"""Purchase-order validation and session-scoped duplicate detection."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Literal


Severity = Literal["error", "warning", "info"]
ValidationStatus = Literal["blocked", "needs_attention", "checks_passed"]


@dataclass(frozen=True)
class ValidationIssue:
    field_name: str
    severity: Severity
    explanation: str
    suggested_action: str
    extracted_value: str | None = None
    expected_value: str | None = None
    line_number: int | None = None


@dataclass(frozen=True)
class ValidationResult:
    status: ValidationStatus
    issues: tuple[ValidationIssue, ...]
    checks_passed: int

    @property
    def errors(self) -> tuple[ValidationIssue, ...]:
        return tuple(issue for issue in self.issues if issue.severity == "error")

    @property
    def warnings(self) -> tuple[ValidationIssue, ...]:
        return tuple(issue for issue in self.issues if issue.severity == "warning")

    @property
    def information(self) -> tuple[ValidationIssue, ...]:
        return tuple(issue for issue in self.issues if issue.severity == "info")


@dataclass(frozen=True)
class DuplicateMatch:
    document_id: str | None
    match_type: Literal["file", "purchase_order"]
    purchase_order_number: str | None
    buyer_customer_name: str | None


_CURRENCY_DECIMALS = {
    "INR": 2,
    "USD": 2,
    "EUR": 2,
    "GBP": 2,
    "JPY": 0,
    "KRW": 0,
}
_CURRENCY_ALIASES = {
    "₹": "INR",
    "INR": "INR",
    "INDIAN RUPEE": "INR",
    "$": "USD",
    "USD": "USD",
    "US DOLLAR": "USD",
    "€": "EUR",
    "EUR": "EUR",
    "EURO": "EUR",
    "£": "GBP",
    "GBP": "GBP",
    "POUND STERLING": "GBP",
    "¥": "JPY",
    "JPY": "JPY",
    "KRW": "KRW",
}
_UNAMBIGUOUS_DATE_FORMATS = (
    "%Y/%m/%d",
    "%d %b %Y",
    "%d %B %Y",
    "%B %d, %Y",
    "%b %d, %Y",
)


def _as_mapping(record: object) -> Mapping[str, object]:
    if isinstance(record, Mapping):
        return record
    model_dump = getattr(record, "model_dump", None)
    if callable(model_dump):
        dumped = model_dump(mode="python")
        if isinstance(dumped, Mapping):
            return dumped
    return {}


def _is_missing(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _decimal(value: object) -> tuple[Decimal | None, bool]:
    if _is_missing(value):
        return None, True
    if isinstance(value, bool):
        return None, False
    source = str(value).strip()
    if "," in source:
        if not re.fullmatch(r"[+-]?(?:\d{1,3}(?:,\d{3})+)(?:\.\d+)?", source):
            return None, False
        source = source.replace(",", "")
    try:
        parsed = Decimal(source)
    except (InvalidOperation, ValueError):
        return None, False
    return (parsed, parsed.is_finite())


def _date_value(value: object) -> tuple[date | None, Literal["valid", "ambiguous", "invalid"]]:
    if isinstance(value, datetime):
        return value.date(), "valid"
    if isinstance(value, date):
        return value, "valid"
    if not isinstance(value, str) or not value.strip():
        return None, "invalid"

    source = value.strip()
    try:
        parsed = date.fromisoformat(source)
        if parsed.isoformat() == source:
            return parsed, "valid"
    except ValueError:
        pass

    numeric_date = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", source)
    if numeric_date:
        first, second = int(numeric_date.group(1)), int(numeric_date.group(2))
        if first == second:
            day, month = first, second
        elif first <= 12 and second <= 12:
            return None, "ambiguous"
        elif first > 12 and second <= 12:
            day, month = first, second
        elif second > 12 and first <= 12:
            month, day = first, second
        else:
            return None, "invalid"
        year = int(numeric_date.group(3))
        if year < 100:
            year += 2000 if year < 70 else 1900
        try:
            return date(year, month, day), "valid"
        except ValueError:
            return None, "invalid"

    for date_format in _UNAMBIGUOUS_DATE_FORMATS:
        try:
            return datetime.strptime(source, date_format).date(), "valid"
        except ValueError:
            continue
    return None, "invalid"


def _currency_code(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    return _CURRENCY_ALIASES.get(value.strip().upper())


def _display_decimal(value: Decimal, currency: str | None) -> str:
    places = _CURRENCY_DECIMALS.get(currency or "", 2)
    quantum = Decimal(1).scaleb(-places)
    return f"{value.quantize(quantum, rounding=ROUND_HALF_UP):,.{places}f}"


def _normalized_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.casefold().split())


def _supplier_is_delivery_address(supplier: object, delivery_address: object) -> bool:
    if not isinstance(supplier, str) or not supplier.strip():
        return False
    if re.match(
        r"^\s*(?:delivery|shipping|ship\s+to|deliver\s+to)\s+address\s*[:#]",
        supplier,
        flags=re.IGNORECASE,
    ):
        return True
    normalized_supplier = re.sub(r"[^a-z0-9]", "", supplier.casefold())
    normalized_address = re.sub(
        r"[^a-z0-9]",
        "",
        delivery_address.casefold(),
    ) if isinstance(delivery_address, str) else ""
    return bool(normalized_address and normalized_supplier == normalized_address)


def find_duplicate_document(
    *,
    document_hash: str | None,
    purchase_order_number: object,
    buyer_customer_name: object,
    session_documents: Sequence[Mapping[str, object]],
    current_document_id: str | None = None,
) -> DuplicateMatch | None:
    """Find a matching file or purchase-order identity in this session only."""
    current_po = _normalized_text(purchase_order_number)
    current_buyer = _normalized_text(buyer_customer_name)

    for existing in session_documents:
        existing_id = existing.get("document_id")
        if current_document_id and existing_id == current_document_id:
            continue
        existing_hash = existing.get("document_hash")
        if document_hash and isinstance(existing_hash, str) and document_hash == existing_hash:
            return DuplicateMatch(
                document_id=str(existing_id) if existing_id else None,
                match_type="file",
                purchase_order_number=(
                    str(existing["purchase_order_number"])
                    if existing.get("purchase_order_number") is not None
                    else None
                ),
                buyer_customer_name=(
                    str(existing["buyer_customer_name"])
                    if existing.get("buyer_customer_name") is not None
                    else None
                ),
            )

        existing_po = _normalized_text(existing.get("purchase_order_number"))
        existing_buyer = _normalized_text(existing.get("buyer_customer_name"))
        if current_po and current_buyer and current_po == existing_po and current_buyer == existing_buyer:
            return DuplicateMatch(
                document_id=str(existing_id) if existing_id else None,
                match_type="purchase_order",
                purchase_order_number=(
                    str(existing["purchase_order_number"])
                    if existing.get("purchase_order_number") is not None
                    else None
                ),
                buyer_customer_name=(
                    str(existing["buyer_customer_name"])
                    if existing.get("buyer_customer_name") is not None
                    else None
                ),
            )
    return None


def validate_order(
    record: object,
    *,
    document_hash: str | None = None,
    session_documents: Sequence[Mapping[str, object]] = (),
    current_document_id: str | None = None,
    rounding_tolerance: Decimal | None = None,
) -> ValidationResult:
    """Validate extracted or edited fields without changing their source values."""
    data = _as_mapping(record)
    issues: list[ValidationIssue] = []
    checks_passed = 0

    def add_issue(
        field_name: str,
        severity: Severity,
        explanation: str,
        action: str,
        value: object = None,
        expected: object = None,
        line_number: int | None = None,
    ) -> None:
        issues.append(
            ValidationIssue(
                field_name=field_name,
                severity=severity,
                explanation=explanation,
                suggested_action=action,
                extracted_value=None if value is None else str(value),
                expected_value=None if expected is None else str(expected),
                line_number=line_number,
            )
        )

    required_fields = (
        ("purchase_order_number", "Purchase order number"),
        ("purchase_order_date", "Purchase order date"),
        ("buyer_customer_name", "Buyer or customer"),
        ("supplier_name", "Supplier"),
        ("currency", "Currency"),
        ("grand_total", "Grand total"),
    )
    for field_name, label in required_fields:
        if _is_missing(data.get(field_name)):
            add_issue(
                field_name,
                "error",
                f"{label} is missing.",
                f"Check the purchase order and enter the {label.lower()}.",
            )
        elif field_name == "supplier_name" and _supplier_is_delivery_address(
            data.get(field_name),
            data.get("delivery_address"),
        ):
            add_issue(
                field_name,
                "error",
                "The supplier field contains a delivery address, not a supplier business name.",
                "Remove the address from the supplier field. Enter a supplier only if it is printed on the source; otherwise request clarification before approval.",
                data.get(field_name),
                "A supplier business name from the source document",
            )
        else:
            checks_passed += 1

    order_date, order_date_status = _date_value(data.get("purchase_order_date"))
    if not _is_missing(data.get("purchase_order_date")):
        if order_date_status == "ambiguous":
            add_issue(
                "purchase_order_date",
                "warning",
                "The purchase order date can be read in more than one way.",
                "Compare it with the original document and enter the intended date.",
                data.get("purchase_order_date"),
                "YYYY-MM-DD",
            )
        elif order_date_status == "invalid":
            add_issue(
                "purchase_order_date",
                "error",
                "The purchase order date is not a valid supported date.",
                "Enter a valid date, preferably in YYYY-MM-DD format.",
                data.get("purchase_order_date"),
            )
        else:
            checks_passed += 1

    delivery_value = data.get("delivery_date")
    delivery_date: date | None = None
    if not _is_missing(delivery_value):
        delivery_date, delivery_status = _date_value(delivery_value)
        if delivery_status == "ambiguous":
            add_issue(
                "delivery_date",
                "warning",
                "The delivery date can be read in more than one way.",
                "Compare it with the original document and enter the intended date.",
                delivery_value,
                "YYYY-MM-DD",
            )
        elif delivery_status == "invalid":
            add_issue(
                "delivery_date",
                "error",
                "The delivery date is not a valid supported date.",
                "Enter a valid date or leave it blank if it is not shown.",
                delivery_value,
            )
        elif order_date and delivery_date and delivery_date < order_date:
            add_issue(
                "delivery_date",
                "warning",
                "The delivery date is earlier than the purchase order date.",
                "Check both dates against the original document.",
                delivery_value,
                data.get("purchase_order_date"),
            )
        else:
            checks_passed += 1

    currency_value = data.get("currency")
    currency_code = _currency_code(currency_value)
    if not _is_missing(currency_value) and currency_code is None:
        add_issue(
            "currency",
            "warning",
            "The currency is not one of the supported currency codes.",
            "Confirm the currency shown on the purchase order.",
            currency_value,
        )
    elif currency_code:
        checks_passed += 1

    line_items_value = data.get("line_items")
    line_items = (
        [item for item in line_items_value if isinstance(item, Mapping)]
        if isinstance(line_items_value, Sequence) and not isinstance(line_items_value, (str, bytes))
        else []
    )
    if not line_items:
        add_issue(
            "line_items",
            "error",
            "At least one product line is required.",
            "Add the product details shown on the purchase order.",
        )
    else:
        checks_passed += 1

    line_amounts: list[Decimal | None] = []
    line_values_valid = True
    for index, item in enumerate(line_items, start=1):
        description = item.get("product_description", item.get("product_name"))
        if _is_missing(description):
            add_issue(
                "product_description",
                "error",
                "A product description is missing.",
                "Enter the description from the purchase order.",
                description,
                line_number=index,
            )
        else:
            checks_passed += 1
        item_number = item.get("item_number")
        if (
            isinstance(item_number, str)
            and isinstance(description, str)
            and _normalized_text(item_number)
            and _normalized_text(item_number) == _normalized_text(description)
        ):
            add_issue(
                "item_number",
                "warning",
                f"Product line {index} uses the product description as its item number.",
                "Confirm the source explicitly identifies this value as an item number; otherwise leave the item number blank.",
                item_number,
                line_number=index,
            )
        unit = item.get("unit_of_measurement", item.get("unit_of_measure"))
        if _is_missing(unit):
            add_issue(
                "unit_of_measurement",
                "info",
                f"No unit of measurement is recorded for product line {index}.",
                "Check the source for a quantity unit. Do not infer one; leave it blank if it is not shown.",
                line_number=index,
            )

        parsed_values: dict[str, Decimal | None] = {}
        for field_name, label, required in (
            ("quantity", "Quantity", True),
            ("unit_price", "Unit price", True),
            ("line_amount", "Line amount", False),
        ):
            raw_value = item.get(field_name)
            if _is_missing(raw_value):
                parsed_values[field_name] = None
                if required:
                    line_values_valid = False
                    add_issue(
                        field_name,
                        "error",
                        f"Product line {index} is missing its {label.lower()}.",
                        f"Enter the {label.lower()} shown on the purchase order.",
                        line_number=index,
                    )
                continue
            number, is_valid = _decimal(raw_value)
            if not is_valid or number is None:
                line_values_valid = False
                parsed_values[field_name] = None
                add_issue(
                    field_name,
                    "error",
                    f"Product line {index} has an invalid {label.lower()}.",
                    f"Enter a valid numeric {label.lower()}.",
                    raw_value,
                    line_number=index,
                )
                continue
            if number < 0 or (field_name == "quantity" and number == 0):
                line_values_valid = False
                parsed_values[field_name] = number
                add_issue(
                    field_name,
                    "error",
                    f"Product line {index} has a {label.lower()} that must be "
                    f"{'greater than zero' if field_name == 'quantity' else 'zero or greater'}.",
                    f"Check the {label.lower()} against the purchase order.",
                    raw_value,
                    line_number=index,
                )
                continue
            parsed_values[field_name] = number
            checks_passed += 1

        quantity = parsed_values.get("quantity")
        unit_price = parsed_values.get("unit_price")
        printed_line_amount = parsed_values.get("line_amount")
        line_amounts.append(printed_line_amount)
        if quantity is not None and unit_price is not None and printed_line_amount is not None:
            places = _CURRENCY_DECIMALS.get(currency_code or "", 2)
            quantum = Decimal(1).scaleb(-places)
            calculated = (quantity * unit_price).quantize(quantum, rounding=ROUND_HALF_UP)
            tolerance = rounding_tolerance if rounding_tolerance is not None else quantum
            if abs(calculated - printed_line_amount) > tolerance:
                add_issue(
                    "line_amount",
                    "error",
                    f"Product line {index} amount does not match quantity multiplied by unit price.",
                    "Check the printed amount. Only change it if the source document confirms a correction.",
                    printed_line_amount,
                    _display_decimal(calculated, currency_code),
                    line_number=index,
                )
            else:
                checks_passed += 1
        elif quantity is not None and unit_price is not None:
            add_issue(
                "line_amount",
                "info",
                f"Product line {index} has no printed line amount, so that line total cannot be checked.",
                "Compare the quantity and unit price with the original document.",
                line_number=index,
            )

    for index, item in enumerate(line_items, start=1):
        line_currency = item.get("currency")
        if _is_missing(line_currency):
            continue
        line_currency_code = _currency_code(line_currency)
        if line_currency_code is None:
            add_issue(
                "currency",
                "warning",
                f"Product line {index} uses an unsupported currency.",
                "Confirm the currency shown for this line.",
                line_currency,
                line_number=index,
            )
        elif currency_code and line_currency_code != currency_code:
            add_issue(
                "currency",
                "warning",
                f"Product line {index} currency differs from the purchase order currency.",
                "Confirm that all amounts use the intended currency.",
                line_currency,
                currency_code,
                line_number=index,
            )

    financial_values: dict[str, Decimal | None] = {}
    for field_name, label in (
        ("subtotal", "Subtotal"),
        ("discount", "Discount"),
        ("tax", "Tax"),
        ("shipping_charges", "Shipping charges"),
        ("grand_total", "Grand total"),
    ):
        raw_value = data.get(field_name)
        if _is_missing(raw_value):
            financial_values[field_name] = None
            continue
        number, is_valid = _decimal(raw_value)
        if not is_valid or number is None:
            financial_values[field_name] = None
            add_issue(
                field_name,
                "error",
                f"{label} is not a valid numeric amount.",
                f"Enter a valid {label.lower()} or leave it blank if it is not shown.",
                raw_value,
            )
        elif number < 0:
            financial_values[field_name] = number
            add_issue(
                field_name,
                "error",
                f"{label} cannot be negative.",
                f"Check the {label.lower()} against the purchase order.",
                raw_value,
            )
        else:
            financial_values[field_name] = number
            checks_passed += 1

    if line_items:
        valid_line_amounts = all(amount is not None for amount in line_amounts)
        calculated_subtotal: Decimal | None = None
        if valid_line_amounts and line_values_valid:
            calculated_subtotal = sum(
                (amount for amount in line_amounts if amount is not None),
                start=Decimal(0),
            )
            subtotal = financial_values.get("subtotal")
            if subtotal is not None:
                places = _CURRENCY_DECIMALS.get(currency_code or "", 2)
                quantum = Decimal(1).scaleb(-places)
                calculated_subtotal = calculated_subtotal.quantize(quantum, rounding=ROUND_HALF_UP)
                tolerance = rounding_tolerance if rounding_tolerance is not None else quantum
                if abs(calculated_subtotal - subtotal) > tolerance:
                    add_issue(
                        "subtotal",
                        "error",
                        "Subtotal does not match the sum of the printed product line amounts.",
                        "Check the subtotal and each line amount against the original document.",
                        subtotal,
                        _display_decimal(calculated_subtotal, currency_code),
                    )
                else:
                    checks_passed += 1
            else:
                add_issue(
                    "subtotal",
                    "info",
                    "No printed subtotal was found. The calculated line sum is provided for comparison only.",
                    "Use the printed document value if a subtotal is required.",
                    expected=_display_decimal(calculated_subtotal, currency_code),
                )
        elif financial_values.get("subtotal") is not None:
            add_issue(
                "subtotal",
                "info",
                "Subtotal cannot be checked because one or more product line amounts are missing or invalid.",
                "Review the product line amounts against the original document.",
            )

        printed_subtotal = financial_values.get("subtotal")
        base_subtotal = printed_subtotal if printed_subtotal is not None else calculated_subtotal
        discount = financial_values.get("discount")
        tax = financial_values.get("tax")
        shipping = financial_values.get("shipping_charges")
        if base_subtotal is None:
            add_issue(
                "grand_total",
                "info",
                "Grand total cannot be recalculated because no usable subtotal is available.",
                "Compare the grand total with the original document.",
            )
        elif discount is None or tax is None or shipping is None:
            add_issue(
                "grand_total",
                "info",
                "Grand total cannot be recalculated because one or more discount, tax, or shipping values are not provided.",
                "Check the document for these values. Missing amounts are not assumed to be zero.",
            )
        else:
            calculated_total = base_subtotal - discount + tax + shipping
            if calculated_total < 0:
                add_issue(
                    "grand_total",
                    "error",
                    "The financial components produce a negative grand total.",
                    "Check the subtotal, discount, tax, and shipping amounts.",
                    expected=_display_decimal(calculated_total, currency_code),
                )
            else:
                places = _CURRENCY_DECIMALS.get(currency_code or "", 2)
                quantum = Decimal(1).scaleb(-places)
                calculated_total = calculated_total.quantize(quantum, rounding=ROUND_HALF_UP)
                printed_total = financial_values.get("grand_total")
                if printed_total is not None:
                    tolerance = rounding_tolerance if rounding_tolerance is not None else quantum
                    if abs(calculated_total - printed_total) > tolerance:
                        add_issue(
                            "grand_total",
                            "error",
                            "Grand total does not match subtotal minus discount plus tax and shipping.",
                            "Check each printed amount. Do not replace a source value unless the document confirms it.",
                            printed_total,
                            _display_decimal(calculated_total, currency_code),
                        )
                    else:
                        checks_passed += 1

    duplicate = find_duplicate_document(
        document_hash=document_hash,
        purchase_order_number=data.get("purchase_order_number"),
        buyer_customer_name=data.get("buyer_customer_name"),
        session_documents=session_documents,
        current_document_id=current_document_id,
    )
    if duplicate:
        if duplicate.match_type == "file":
            explanation = "This exact PDF was already added during this session."
        else:
            explanation = (
                "A purchase order with the same number and buyer was already added during this session."
            )
        add_issue(
            "duplicate",
            "warning",
            explanation,
            "Check the earlier document before continuing. Duplicate checks are limited to this session.",
            duplicate.purchase_order_number,
        )

    if any(issue.severity == "error" for issue in issues):
        status: ValidationStatus = "blocked"
    elif any(issue.severity == "warning" for issue in issues):
        status = "needs_attention"
    else:
        status = "checks_passed"
    return ValidationResult(status, tuple(issues), checks_passed)


def validate_purchase_order(record: object) -> list[str]:
    """Compatibility wrapper retained for the original basic validator callers."""
    data = _as_mapping(record)
    errors: list[str] = []
    if _is_missing(data.get("purchase_order_number")):
        errors.append("Purchase order number is required.")
    if _is_missing(data.get("customer")):
        errors.append("Customer is required.")
    order_date = data.get("order_date")
    if _is_missing(order_date):
        errors.append("Order date is required.")
    elif not isinstance(order_date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", order_date):
        errors.append("Order date must use YYYY-MM-DD format.")
    else:
        try:
            date.fromisoformat(order_date)
        except ValueError:
            errors.append("Order date must use YYYY-MM-DD format.")
    return errors
