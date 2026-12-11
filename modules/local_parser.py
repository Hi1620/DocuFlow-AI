"""Conservative, label-driven purchase-order parsing from PDF text."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re
from typing import Any


_FIELD_LABELS = {
    "purchase_order_number": (
        r"purchase\s+order\s+(?:number|no\.?|#)",
        r"po\s*(?:number|no\.?|#)",
        r"order\s+(?:number|no\.?)",
        r"reference",
        r"ref\.?",
    ),
    "purchase_order_date": (
        r"purchase\s+order\s+date",
        r"order\s+date",
        r"placed\s+on",
        r"issued",
        r"date",
    ),
    "delivery_date": (
        r"required\s+delivery\s+date",
        r"delivery\s+date",
        r"deliver\s+by",
    ),
    "buyer_customer_name": (
        r"buyer(?:\s+customer)?(?:\s+name)?",
        r"customer",
        r"sold\s+to",
        r"bill\s+to",
    ),
    "supplier_name": (r"supplier", r"vendor", r"seller", r"exporter"),
    "delivery_address": (
        r"ship\s+to",
        r"deliver\s+to",
        r"delivery\s+address",
        r"shipping\s+address",
    ),
    "payment_terms": (r"payment\s+terms", r"payment", r"terms"),
    "currency": (r"currency",),
    "subtotal": (r"subtotal", r"net\s+goods\s+amount", r"merchandise\s+total"),
    "discount": (r"discount",),
    "tax": (r"tax(?:\s*\([^)]*\))?", r"vat", r"gst"),
    "shipping_charges": (r"shipping(?:\s+charges)?", r"freight"),
    "grand_total": (
        r"grand\s+total(?:\s*\([^)]*\))?",
        r"order\s+total",
        r"total(?:\s*\([^)]*\))?",
    ),
}

_SECTION_LABELS = {
    "buyer_customer_name": {"buyer", "customer", "sold to", "bill to"},
    "supplier_name": {"supplier", "vendor", "seller", "exporter"},
}
_AMOUNT_FIELDS = {
    "subtotal",
    "discount",
    "tax",
    "shipping_charges",
    "grand_total",
}
_MONEY_RE = re.compile(
    r"(?P<currency>INR|GBP|EUR|USD|CAD|AUD|JPY|₹|£|€|\$)?\s*"
    r"(?P<amount>-?\d[\d,]*(?:\.\d+)?)(?!\d)",
    re.IGNORECASE,
)
_CURRENCY_CODES = {
    "₹": "INR",
    "£": "GBP",
    "€": "EUR",
    "$": "USD",
}
_FIELD_BOUNDARY_LABELS = sorted(
    {
        label
        for labels in _FIELD_LABELS.values()
        for label in labels
        if label not in {r"date", r"payment", r"terms", r"total"}
    },
    key=len,
    reverse=True,
)
_FIELD_BOUNDARY_RE = re.compile(
    r"\s+(?=(?:"
    + "|".join(f"(?:{label})" for label in _FIELD_BOUNDARY_LABELS)
    + r")(?:\s*\([^)]*\))?\s*[:#])",
    re.IGNORECASE,
)
_ALL_SECTION_LABELS = {
    label.casefold().rstrip(":")
    for labels in _SECTION_LABELS.values()
    for label in labels
}


def _clean(value: str) -> str | None:
    cleaned = re.sub(r"\s+", " ", value).strip(" \t:|#-")
    if not cleaned or cleaned.casefold() in {"n/a", "na", "none", "null", "-"}:
        return None
    return cleaned


def _segments(lines: list[str]) -> list[str]:
    result: list[str] = []
    for line in lines:
        parts = _FIELD_BOUNDARY_RE.split(line)
        for part in parts:
            result.extend(
                item.strip()
                for item in re.split(r"\s*\|\s*", part)
                if item.strip()
            )
    return result


def _field_value(line: str, field: str) -> str | None:
    for label in _FIELD_LABELS[field]:
        match = re.match(
            rf"^\s*(?:{label})(?:\s*\([^)]*\))?\s*[:#]?\s*(.*?)\s*$",
            line,
            flags=re.IGNORECASE,
        )
        if match:
            value = match.group(1)
            value = _FIELD_BOUNDARY_RE.split(value, maxsplit=1)[0]
            return _clean(value)
    return None


def _is_standalone_label(line: str, field: str) -> bool:
    return any(
        re.fullmatch(
            rf"\s*(?:{label})(?:\s*\([^)]*\))?\s*[:#]?\s*(?:INR|GBP|EUR|USD|CAD|AUD|JPY)?\s*",
            line,
            flags=re.IGNORECASE,
        )
        for label in _FIELD_LABELS[field]
    )


def _parse_number(value: str) -> float | None:
    match = _MONEY_RE.search(value)
    if not match:
        return None
    try:
        return float(Decimal(match.group("amount").replace(",", "")))
    except InvalidOperation:
        return None


def _currency(value: str) -> str | None:
    match = _MONEY_RE.search(value)
    if match is None:
        code = re.search(r"\b(INR|GBP|EUR|USD|CAD|AUD|JPY)\b", value, re.IGNORECASE)
        if code:
            return code.group().upper()
        return None
    raw_currency = match.group("currency")
    if raw_currency is None:
        code = re.search(r"\b(INR|GBP|EUR|USD|CAD|AUD|JPY)\b", value, re.IGNORECASE)
        return code.group().upper() if code else None
    return _CURRENCY_CODES.get(raw_currency, raw_currency.upper())


def _labelled_fields(lines: list[str]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for index, line in enumerate(lines):
        for field in _FIELD_LABELS:
            if field in fields:
                continue
            value = _field_value(line, field)
            amount = _parse_number(value) if value is not None else None
            if field in _AMOUNT_FIELDS and amount is None and _is_standalone_label(
                line, field
            ):
                for following in lines[index + 1 : index + 3]:
                    if _is_labeled_field_line(following):
                        break
                    amount = _parse_number(following)
                    if amount is not None:
                        value = following
                        break
            if value is None:
                continue
            if field in _AMOUNT_FIELDS:
                if amount is not None:
                    fields[field] = amount
            elif field == "currency":
                fields[field] = _currency(value)
            else:
                fields[field] = value
    return fields


def _is_labeled_field_line(line: str) -> bool:
    return any(
        _is_standalone_label(line, field)
        or _field_value(line, field) is not None
        for field in _FIELD_LABELS
    )


def _section_value(lines: list[str], field: str) -> str | None:
    section_labels = _SECTION_LABELS[field]
    for index, line in enumerate(lines):
        if line.strip().casefold().rstrip(":") not in section_labels:
            continue
        if index > 0 and lines[index - 1].strip().casefold().rstrip(":") in _ALL_SECTION_LABELS:
            continue
        if index + 1 >= len(lines):
            continue
        candidate = _clean(lines[index + 1])
        if candidate and not _is_labeled_field_line(candidate):
            return candidate
    return None


def _item_from_pipe_line(line: str) -> dict[str, Any] | None:
    cells = [cell.strip() for cell in line.split("|")]
    if len(cells) < 5:
        return None
    quantity_match = re.search(
        r"(?P<quantity>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>[A-Za-z]+)?",
        cells[-3],
    )
    price = _parse_number(cells[-2])
    amount = _parse_number(cells[-1])
    if quantity_match is None or price is None or amount is None:
        return None
    description = _clean(" ".join(cells[1:-3]))
    quantity = _parse_number(quantity_match.group("quantity"))
    if not description or quantity is None:
        return None
    item_number = _clean(cells[0])
    if item_number and item_number.casefold() == description.casefold():
        item_number = None
    return {
        "item_number": item_number,
        "product_name": description,
        "quantity": quantity,
        "unit_of_measurement": quantity_match.group("unit"),
        "unit_price": price,
        "line_amount": amount,
    }


def _table_header_role(value: str) -> str | None:
    label = re.sub(r"\s+", " ", value.strip().casefold()).rstrip(":")
    if re.fullmatch(r"(?:item|line)\s*(?:number|no\.?|#)", label) or re.fullmatch(
        r"(?:sku|product code|product number|item code)", label
    ):
        return "item_number"
    if re.fullmatch(r"(?:product\s+)?(?:description|details?)", label):
        return "description"
    if label == "item":
        return "item"
    if re.fullmatch(r"(?:qty|quantity)", label):
        return "quantity"
    if re.fullmatch(r"(?:unit\s+price|price\s+per\s+unit|rate|price)", label):
        return "unit_price"
    if re.fullmatch(r"(?:line\s+)?(?:amount|total|extended)", label):
        return "line_amount"
    if re.fullmatch(r"(?:unit|uom|unit\s+of\s+measure(?:ment)?|measure)", label):
        return "unit"
    return None


def _normalized_table_roles(roles: list[str]) -> list[str] | None:
    if "item" in roles:
        roles = [
            "item_number" if role == "item" and "description" in roles else
            "description" if role == "item" else role
            for role in roles
        ]
    required = {"description", "quantity", "unit_price", "line_amount"}
    if not required.issubset(roles):
        return None
    if len(set(roles)) != len(roles):
        return None
    return roles


def _line_item_from_cells(
    cells: list[str],
    roles: list[str],
) -> dict[str, Any] | None:
    if len(cells) != len(roles):
        return None
    values = dict(zip(roles, cells))
    quantity_match = re.fullmatch(
        r"\s*(?P<quantity>\d[\d,]*(?:\.\d+)?)"
        r"(?:\s+(?P<unit>[A-Za-z][A-Za-z0-9./_-]*))?\s*",
        values.get("quantity", ""),
    )
    quantity = (
        _parse_number(quantity_match.group("quantity"))
        if quantity_match
        else None
    )
    price = _parse_number(values.get("unit_price", ""))
    amount = _parse_number(values.get("line_amount", ""))
    if quantity is None or price is None or amount is None:
        return None
    description = _clean(values.get("description", ""))
    item_number = _clean(values.get("item_number", ""))
    if item_number and description and item_number.casefold() == description.casefold():
        item_number = None
    unit = _clean(values.get("unit", "")) if "unit" in values else None
    if quantity_match and quantity_match.group("unit"):
        unit = quantity_match.group("unit")
    return {
        "item_number": item_number,
        "product_name": description,
        "quantity": quantity,
        "unit_of_measurement": unit,
        "unit_price": price,
        "line_amount": amount,
    }


def _table_items(lines: list[str]) -> list[dict[str, Any]]:
    items = [item for line in lines if (item := _item_from_pipe_line(line))]
    if items:
        return items

    for header_index, line in enumerate(lines):
        aligned_cells = re.split(r"\s{2,}", line.strip())
        aligned_roles = _normalized_table_roles(
            [role for cell in aligned_cells if (role := _table_header_role(cell))]
        )
        if aligned_roles and len(aligned_cells) == len(aligned_roles):
            stop_index = next(
                (
                    index
                    for index in range(header_index + 1, len(lines))
                    if any(
                        _field_value(lines[index], field) is not None
                        for field in _AMOUNT_FIELDS
                    )
                ),
                len(lines),
            )
            for row in lines[header_index + 1 : stop_index]:
                row_cells = re.split(r"\s{2,}", row.strip())
                item = _line_item_from_cells(row_cells, aligned_roles)
                if item:
                    items.append(item)
            if items:
                return items

        header_roles: list[str] = []
        header_end = header_index
        for index in range(header_index, min(header_index + 8, len(lines))):
            role = _table_header_role(lines[index])
            if role is None:
                break
            header_roles.append(role)
            normalized_roles = _normalized_table_roles(header_roles.copy())
            if normalized_roles:
                header_end = index
                stop_index = next(
                    (
                        following
                        for following in range(header_end + 1, len(lines))
                        if any(
                            _field_value(lines[following], field) is not None
                            for field in _AMOUNT_FIELDS
                        )
                    ),
                    len(lines),
                )
                cursor = header_end + 1
                while cursor + len(normalized_roles) <= stop_index:
                    cells = lines[cursor : cursor + len(normalized_roles)]
                    item = _line_item_from_cells(cells, normalized_roles)
                    if item:
                        items.append(item)
                    cursor += len(normalized_roles)
                if items:
                    return items
    return items


def parse_purchase_order_text(text: str) -> dict[str, Any]:
    """Return only fields supported by explicit text labels and table structure."""
    raw_lines = [line.strip() for line in text.splitlines() if line.strip()]
    lines = _segments(raw_lines)
    fields = _labelled_fields(lines)

    for field in _SECTION_LABELS:
        if field not in fields:
            value = _section_value(lines, field)
            if value is not None:
                fields[field] = value

    if "purchase_order_number" not in fields:
        for index, line in enumerate(lines[:-1]):
            if re.fullmatch(r"purchase\s+order", line, re.IGNORECASE):
                candidate = _clean(lines[index + 1])
                if candidate and re.fullmatch(
                    r"[A-Za-z0-9][A-Za-z0-9/-]{1,39}", candidate
                ):
                    fields["purchase_order_number"] = candidate
                    break

    if "currency" not in fields:
        for line in lines:
            found = _currency(line)
            if found:
                fields["currency"] = found
                break

    if "line_items" not in fields:
        items = _table_items(raw_lines)
        if items:
            fields["line_items"] = items

    return fields
