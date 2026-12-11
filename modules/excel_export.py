"""Approved purchase order workbook generation."""

from __future__ import annotations

import base64
import binascii
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from typing import Any, Mapping

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.drawing.image import Image as WorkbookImage
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.utils import get_column_letter

from modules.database import (
    ApprovalError,
    DocumentNotFoundError,
    current_document_authorization,
    get_document,
    get_document_events,
    record_excel_generated,
)
from modules.validator import validate_order


class ExportNotAllowedError(ApprovalError):
    """Raised when an export is requested for an unapproved or stale revision."""


_NAVY = "16233F"
_GREEN = "1D5A46"
_PALE_GREEN = "E6F3EC"
_LIGHT_GREY = "F3F5F7"
_MID_GREY = "D9DEE5"
_TEXT_GREY = "536171"
_ERROR_FILL = "FCE8E6"
_WARNING_FILL = "FFF4D6"
ORDER_HEADERS = (
    "Purchase order number",
    "Purchase order date",
    "Buyer",
    "Supplier",
    "Delivery date",
    "Delivery address",
    "Payment terms",
    "Currency",
    "Subtotal",
    "Discount",
    "Tax",
    "Shipping charges",
    "Grand total",
    "Approval timestamp (UTC)",
    "Document reference",
)
LINE_ITEM_HEADERS = (
    "Purchase order number",
    "Item number",
    "Product description",
    "Quantity",
    "Unit of measurement",
    "Unit price",
    "Line amount",
    "Currency",
)
SUMMARY_HEADERS = (
    "Document filename",
    "Document reference",
    "Approval status",
    "Approved revision",
    "Validation summary",
    "Number of corrected fields",
    "AI processing duration (seconds)",
    "Approval timestamp",
    "Organization name",
    "Organization code",
    "Uploaded by",
    "Uploaded employee ID",
    "Authorized by",
    "Authorized employee ID",
    "Authorization method",
    "Authorization status",
    "Authorization timestamp",
    "User comment",
)

def _decimal_or_text(value: Any) -> Decimal | str | None:
    if value is None or value == "":
        return None
    try:
        parsed = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return str(value)
    if not parsed.is_finite():
        return str(value)
    return parsed


def _date_or_text(value: Any) -> date | str | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return value
    return str(value)


def _write_literal(cell: Any, value: Any) -> None:
    cell.value = "" if value is None else str(value)
    cell.data_type = "s"
    cell.number_format = "@"
    cell.alignment = Alignment(vertical="top", wrap_text=True)


def _write_value(cell: Any, value: Any, kind: str) -> None:
    if kind == "number":
        parsed = _decimal_or_text(value)
        if isinstance(parsed, Decimal):
            cell.value = parsed
            cell.number_format = "#,##0.00;[Red]-#,##0.00"
            return
        _write_literal(cell, parsed)
        return
    if kind == "date":
        parsed_date = _date_or_text(value)
        if isinstance(parsed_date, date):
            cell.value = datetime.combine(parsed_date, datetime.min.time())
            cell.number_format = "yyyy-mm-dd"
            return
        _write_literal(cell, parsed_date)
        return
    if kind == "datetime":
        parsed_datetime = _excel_timestamp(value)
        if parsed_datetime is not None:
            cell.value = parsed_datetime
            cell.number_format = "yyyy-mm-dd hh:mm"
            return
        _write_literal(cell, value)
        return
    _write_literal(cell, value)


def _style_sheet(sheet: Any) -> None:
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    sheet.sheet_view.showGridLines = False
    for cell in sheet[1]:
        cell.fill = PatternFill("solid", fgColor=_NAVY)
        cell.font = Font(name="Aptos", size=10, bold=True, color="FFFFFF")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    sheet.row_dimensions[1].height = 30
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            if cell.row % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="F7F8FC")
            cell.font = Font(name="Aptos", size=10, color=_NAVY)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    for column_cells in sheet.columns:
        column_index = column_cells[0].column
        values = [str(cell.value or "") for cell in column_cells]
        width = min(max(max((len(value) for value in values), default=0) + 2, 12), 48)
        sheet.column_dimensions[get_column_letter(column_index)].width = width
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0


def _currency_number_format(currency: Any) -> str:
    code = str(currency or "").strip().upper()
    places = 0 if code in {"JPY", "KRW"} else 2
    pattern = "#,##0" if places == 0 else "#,##0.00"
    if not code or len(code) != 3 or not code.isalpha():
        return f"{pattern};[Red]-{pattern}"
    return f'"{code}" {pattern};[Red]-"{code}" {pattern}'


def _set_text(sheet: Any, address: str, value: Any) -> None:
    _write_literal(sheet[address], value)


def _style_report_title(sheet: Any, last_column: int, title: str) -> None:
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_column)
    title_cell = sheet.cell(1, 1)
    _write_literal(title_cell, title)
    title_cell.fill = PatternFill("solid", fgColor=_NAVY)
    title_cell.font = Font(name="Aptos Display", size=18, bold=True, color="FFFFFF")
    title_cell.alignment = Alignment(vertical="center")
    sheet.row_dimensions[1].height = 34
    sheet.sheet_view.showGridLines = False


def _style_section(sheet: Any, row: int, last_column: int, title: str) -> None:
    sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_column)
    cell = sheet.cell(row, 1)
    _write_literal(cell, title)
    cell.fill = PatternFill("solid", fgColor=_GREEN)
    cell.font = Font(name="Aptos", size=10, bold=True, color="FFFFFF")
    cell.alignment = Alignment(vertical="center")
    sheet.row_dimensions[row].height = 22


def _style_table_header(sheet: Any, row: int, first_column: int, last_column: int) -> None:
    for column in range(first_column, last_column + 1):
        cell = sheet.cell(row, column)
        cell.fill = PatternFill("solid", fgColor=_NAVY)
        cell.font = Font(name="Aptos", size=10, bold=True, color="FFFFFF")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    sheet.row_dimensions[row].height = 30


def _apply_print_setup(sheet: Any, print_area: str, *, landscape: bool = True) -> None:
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.orientation = "landscape" if landscape else "portrait"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 1
    sheet.page_margins.left = 0.3
    sheet.page_margins.right = 0.3
    sheet.page_margins.top = 0.45
    sheet.page_margins.bottom = 0.45
    sheet.print_area = print_area


def _registered_logo(logo_url: Any) -> tuple[bytes, str] | None:
    if not isinstance(logo_url, str) or not logo_url.startswith("data:image/"):
        return None
    header, separator, encoded = logo_url.partition(",")
    if not separator or ";base64" not in header:
        return None
    mime_type = header[5:].split(";", 1)[0].lower()
    if mime_type not in {"image/png", "image/jpeg"} or len(encoded) > 2_800_000:
        return None
    try:
        image_data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        return None
    if not image_data or len(image_data) > 2_000_000:
        return None
    return image_data, mime_type


def _add_image(
    sheet: Any,
    image_data: Any,
    mime_type: Any,
    anchor: str,
    *,
    max_width: int,
    max_height: int,
) -> None:
    if not isinstance(image_data, bytes) or mime_type not in {"image/png", "image/jpeg"}:
        return
    image = WorkbookImage(BytesIO(image_data))
    scale = min(max_width / max(image.width, 1), max_height / max(image.height, 1), 1)
    image.width *= scale
    image.height *= scale
    image.anchor = anchor
    sheet.add_image(image)


def _excel_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _display_timestamp(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    display = parsed.strftime("%d %b %Y, %I:%M %p")
    if parsed.tzinfo is None:
        return f"{display} (time zone not recorded)"
    zone = parsed.tzname() or parsed.strftime("%z")
    return f"{display} {zone}"


_FIELD_DISPLAY_LABELS = {
    "purchase_order_number": "Purchase order number",
    "purchase_order_date": "Order date",
    "buyer_customer_name": "Buyer",
    "supplier_name": "Supplier",
    "currency": "Currency",
    "delivery_date": "Delivery date",
    "delivery_address": "Delivery address",
    "payment_terms": "Payment terms",
    "line_items": "Product line items",
    "item_number": "Item number",
    "product_description": "Product description",
    "quantity": "Quantity",
    "unit_of_measurement": "Unit of measurement",
    "unit_price": "Unit price",
    "line_amount": "Line amount",
    "subtotal": "Subtotal",
    "discount": "Discount",
    "tax": "Tax",
    "shipping_charges": "Shipping",
    "grand_total": "Grand total",
    "duplicate": "Possible duplicate",
}

_EVENT_DISPLAY_LABELS = {
    "uploaded": "Document Uploaded",
    "processed": "Document Processed",
    "document_processed": "Document Processed",
    "reviewed": "Human Review Completed",
    "approved": "Purchase Order Approved",
    "authorized": "Authorization Completed",
    "document_authorized": "Authorization Completed",
    "authorization_revoked": "Authorization Revoked",
    "rejected": "Manager Rejection Recorded",
    "ai_processing_metadata": "AI Processing Details Recorded",
    "excel_generated": "Excel Workbook Generated",
}


def _field_comparison_rows(
    original: Mapping[str, Any],
    reviewed: Mapping[str, Any],
) -> list[tuple[str, Any, Any, str]]:
    rows: list[tuple[str, Any, Any, str]] = []
    fields = (
        ("Purchase order number", ("purchase_order_number",), ("purchase_order_number",)),
        ("Order date", ("purchase_order_date",), ("purchase_order_date",)),
        ("Buyer", ("buyer_customer_name",), ("buyer_customer_name",)),
        ("Supplier", ("supplier_name",), ("supplier_name",)),
        ("Currency", ("currency",), ("currency",)),
        ("Delivery date", ("delivery_date",), ("delivery_date",)),
        ("Delivery address", ("delivery_address",), ("delivery_address",)),
        ("Payment terms", ("payment_terms",), ("payment_terms",)),
        ("Subtotal", ("subtotal",), ("subtotal",)),
        ("Discount", ("discount",), ("discount",)),
        ("Tax", ("tax",), ("tax",)),
        ("Shipping", ("shipping_charges",), ("shipping_charges",)),
        ("Grand total", ("grand_total",), ("grand_total",)),
    )
    for label, original_keys, reviewed_keys in fields:
        old = next((original.get(key) for key in original_keys if key in original), None)
        new = next((reviewed.get(key) for key in reviewed_keys if key in reviewed), None)
        if old is not None or new is not None:
            rows.append((label, old, new, "Yes" if str(old) != str(new) else "No"))

    original_items = original.get("line_items")
    reviewed_items = reviewed.get("line_items")
    original_items = original_items if isinstance(original_items, list) else []
    reviewed_items = reviewed_items if isinstance(reviewed_items, list) else []
    item_fields = (
        ("Item number", "item_number", "item_number"),
        ("Product description", "product_name", "product_description"),
        ("Quantity", "quantity", "quantity"),
        ("Unit of measurement", "unit_of_measurement", "unit_of_measurement"),
        ("Unit price", "unit_price", "unit_price"),
        ("Line amount", "line_amount", "line_amount"),
    )
    for index in range(max(len(original_items), len(reviewed_items))):
        old_item = original_items[index] if index < len(original_items) else {}
        new_item = reviewed_items[index] if index < len(reviewed_items) else {}
        if not isinstance(old_item, Mapping):
            old_item = {}
        if not isinstance(new_item, Mapping):
            new_item = {}
        for label, old_key, new_key in item_fields:
            old = old_item.get(old_key)
            new = new_item.get(new_key)
            if old is None and old_key == "unit_of_measurement":
                old = old_item.get("unit_of_measure")
            if new is None and new_key == "unit_of_measurement":
                new = new_item.get("unit_of_measure")
            if old is not None or new is not None:
                rows.append(
                    (
                        f"Product line {index + 1} — {label}",
                        old,
                        new,
                        "Yes" if str(old) != str(new) else "No",
                    )
                )
    return rows


def _build_enterprise_workbook(document: Mapping[str, Any]) -> bytes:
    revision = document["current_revision"]
    reviewed = revision["reviewed_data"]
    items = reviewed.get("line_items") or []
    workbook_kind = str(document.get("workbook_kind") or "purchase_order")
    is_benchmark = workbook_kind == "benchmark"
    is_template = workbook_kind == "template"
    validation = revision.get("validation_summary") or {}
    authorization = document.get("authorization") or {}
    corrections = [
        item
        for item in document.get("corrections", [])
        if item.get("revision_id") == revision["revision_id"]
    ]
    corrected_fields = {
        (item.get("field_name"), item.get("line_number")) for item in corrections
    }
    currency = reviewed.get("currency")
    currency_format = _currency_number_format(currency)
    export_timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )
    workbook = Workbook()
    summary = workbook.active
    summary.title = "PO Summary"
    summary.merge_cells("A1:F1")
    _set_text(summary, "A1", document.get("organization_name") or "Organization")
    summary["A1"].fill = PatternFill("solid", fgColor=_NAVY)
    summary["A1"].font = Font(name="Aptos Display", size=17, bold=True, color="FFFFFF")
    summary["A1"].alignment = Alignment(vertical="center")
    summary.merge_cells("A2:F2")
    summary_title = (
        "BENCHMARK REPORT"
        if is_benchmark
        else "BLANK PURCHASE ORDER TEMPLATE"
        if is_template
        else "PURCHASE ORDER"
    )
    _set_text(summary, "A2", summary_title)
    summary["A2"].fill = PatternFill("solid", fgColor=_GREEN)
    summary["A2"].font = Font(name="Aptos", size=12, bold=True, color="FFFFFF")
    summary["A2"].alignment = Alignment(vertical="center")
    summary.merge_cells("A3:F3")
    _set_text(
        summary,
        "A3",
        (
            "Benchmark data — not an approved business record"
            if is_benchmark
            else "Reusable blank form — not an approved business record"
            if is_template
            else (
                f"PO {reviewed.get('purchase_order_number') or ''}  |  "
                f"Status: {document.get('status') or 'Unknown'}"
            )
        ),
    )
    summary["A3"].font = Font(name="Aptos", size=10, color=_TEXT_GREY)
    summary.merge_cells("G1:H3")
    logo = _registered_logo(document.get("organization_logo"))
    if logo:
        _add_image(
            summary,
            logo[0],
            logo[1],
            "G1",
            max_width=150,
            max_height=65,
        )
    summary.row_dimensions[1].height = 32
    summary.row_dimensions[2].height = 24
    summary.row_dimensions[3].height = 22

    _style_section(summary, 5, 8, "ORDER DETAILS")
    detail_rows = (
        (6, "PO Number", reviewed.get("purchase_order_number"), "Buyer", reviewed.get("buyer_customer_name")),
        (7, "PO Date", reviewed.get("purchase_order_date"), "Supplier", reviewed.get("supplier_name")),
        (8, "Delivery Date", reviewed.get("delivery_date"), "Payment Terms", reviewed.get("payment_terms")),
    )
    label_fill = PatternFill("solid", fgColor=_LIGHT_GREY)
    thin_border = Border(bottom=Side(style="thin", color=_MID_GREY))
    for row, left_label, left_value, right_label, right_value in detail_rows:
        summary.merge_cells(start_row=row, start_column=2, end_row=row, end_column=3)
        summary.merge_cells(start_row=row, start_column=5, end_row=row, end_column=8)
        _set_text(summary, f"A{row}", left_label)
        _set_text(summary, f"B{row}", left_value)
        _set_text(summary, f"D{row}", right_label)
        _set_text(summary, f"E{row}", right_value)
        for address in (f"A{row}", f"D{row}"):
            summary[address].fill = label_fill
            summary[address].font = Font(name="Aptos", size=9, bold=True, color=_TEXT_GREY)
        for column in range(1, 9):
            summary.cell(row, column).border = thin_border
            summary.cell(row, column).alignment = Alignment(vertical="center", wrap_text=True)
    for address in ("B7", "B8"):
        parsed_date = _date_or_text(summary[address].value)
        if isinstance(parsed_date, date):
            summary[address].value = datetime.combine(parsed_date, datetime.min.time())
            summary[address].number_format = "dd mmm yyyy"
    summary.merge_cells("B9:H9")
    _set_text(summary, "A9", "Delivery Address")
    _set_text(summary, "B9", reviewed.get("delivery_address"))
    _set_text(summary, "A10", "Source document")
    summary.merge_cells("B10:H10")
    _set_text(summary, "B10", document.get("document_name"))
    _set_text(summary, "A11", "Document reference")
    summary.merge_cells("B11:D11")
    _set_text(summary, "B11", document.get("document_id"))
    _set_text(summary, "E11", "Exported")
    summary.merge_cells("F11:H11")
    _set_text(summary, "F11", _display_timestamp(export_timestamp))
    for row in (9, 10, 11):
        summary[f"A{row}"].fill = label_fill
        summary[f"A{row}"].font = Font(name="Aptos", size=9, bold=True, color=_TEXT_GREY)
        for column in range(1, 9):
            summary.cell(row, column).border = thin_border
            summary.cell(row, column).alignment = Alignment(vertical="center", wrap_text=True)
    summary["E11"].fill = label_fill
    summary["E11"].font = Font(name="Aptos", size=9, bold=True, color=_TEXT_GREY)
    summary.row_dimensions[9].height = 34

    line_header_row = 13
    _style_section(summary, line_header_row - 1, 8, "PURCHASE ORDER ITEMS")
    summary_headers = ("#", "Item number", "Product description", "Quantity", "Unit", "Unit price", "Amount", "Currency")
    for column, header in enumerate(summary_headers, start=1):
        _set_text(summary, f"{get_column_letter(column)}{line_header_row}", header)
    _style_table_header(summary, line_header_row, 1, 8)
    for row, item in enumerate(items, start=line_header_row + 1):
        values = (
            row - line_header_row,
            item.get("item_number"),
            item.get("product_description"),
            item.get("quantity"),
            item.get("unit_of_measurement"),
            item.get("unit_price"),
            item.get("line_amount"),
            currency,
        )
        for column, value in enumerate(values, start=1):
            cell = summary.cell(row, column)
            if column in (1, 4, 6, 7):
                _write_value(cell, value, "number")
                if column in (6, 7):
                    cell.number_format = currency_format
                elif column == 4:
                    cell.number_format = "#,##0.###"
            else:
                _write_literal(cell, value)
            cell.border = thin_border
            if row % 2:
                cell.fill = PatternFill("solid", fgColor="F7F9FB")
    if items:
        summary_table = Table(
            displayName="PurchaseOrderSummaryLines",
            ref=f"A{line_header_row}:H{line_header_row + len(items)}",
        )
        summary_table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium4",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        summary.add_table(summary_table)
    else:
        summary.merge_cells(
            start_row=line_header_row + 1,
            start_column=1,
            end_row=line_header_row + 1,
            end_column=8,
        )
        _set_text(summary, f"A{line_header_row + 1}", "No product lines recorded.")
    totals_start = line_header_row + len(items) + 2
    _style_section(summary, totals_start, 8, "FINANCIAL SUMMARY")
    financial_rows = (
        ("Subtotal", reviewed.get("subtotal")),
        ("Discount", reviewed.get("discount")),
        ("Tax", reviewed.get("tax")),
        ("Shipping", reviewed.get("shipping_charges")),
        ("Grand total", reviewed.get("grand_total")),
    )
    for offset, (label, amount) in enumerate(financial_rows, start=1):
        row = totals_start + offset
        summary.merge_cells(start_row=row, start_column=6, end_row=row, end_column=7)
        _set_text(summary, f"F{row}", label)
        _write_value(summary[f"H{row}"], amount, "number")
        summary[f"H{row}"].number_format = currency_format
        summary[f"F{row}"].font = Font(name="Aptos", size=10, bold=label == "Grand total", color=_NAVY)
        summary[f"H{row}"].font = Font(name="Aptos", size=10, bold=label == "Grand total", color=_NAVY)
        if label == "Grand total":
            summary[f"F{row}"].fill = PatternFill("solid", fgColor=_PALE_GREEN)
            summary[f"H{row}"].fill = PatternFill("solid", fgColor=_PALE_GREEN)
        summary[f"H{row}"].alignment = Alignment(horizontal="right")

    review_section = totals_start + len(financial_rows) + 2
    _style_section(
        summary,
        review_section,
        8,
        "BENCHMARK REVIEW" if is_benchmark else "HUMAN REVIEW",
    )
    review_details = (
        (
            "Reviewer",
            document.get("reviewed_by_name")
            or document.get("reviewed_by_user_id")
            or ("Not recorded" if is_benchmark else None),
            "Review status",
            "Not applicable (template)" if is_template else "Completed",
        ),
        (
            "Reviewer role",
            document.get("reviewed_by_role"),
            "Employee ID",
            document.get("reviewed_by_employee_id"),
        ),
        (
            "Review timestamp",
            _display_timestamp(document.get("approval_timestamp"))
            if is_benchmark
            else _display_timestamp(document.get("reviewed_at")),
            "Corrected fields",
            len(corrected_fields),
        ),
    )
    for offset, (label_a, value_a, label_d, value_d) in enumerate(review_details, start=1):
        row = review_section + offset
        summary.merge_cells(start_row=row, start_column=2, end_row=row, end_column=3)
        summary.merge_cells(start_row=row, start_column=5, end_row=row, end_column=8)
        for address, value in (
            (f"A{row}", label_a),
            (f"B{row}", value_a),
            (f"D{row}", label_d),
            (f"E{row}", value_d),
        ):
            _set_text(summary, address, value)
            summary[address].border = thin_border
            summary[address].alignment = Alignment(vertical="center", wrap_text=True)
        for address in (f"A{row}", f"D{row}"):
            summary[address].fill = label_fill
            summary[address].font = Font(name="Aptos", size=9, bold=True, color=_TEXT_GREY)

    authorization_section = review_section + len(review_details) + 2
    _style_section(
        summary,
        authorization_section,
        8,
        "BUSINESS AUTHORIZATION"
        if not is_benchmark and not is_template
        else "BUSINESS AUTHORIZATION — NOT APPLICABLE",
    )
    not_business_record = "Not applicable — not an approved business record"
    authorization_details = (
        (
            "Approval status",
            not_business_record if is_benchmark or is_template else document.get("status"),
            "Approval timestamp",
            not_business_record
            if is_benchmark or is_template
            else _display_timestamp(document.get("approval_timestamp")),
        ),
        (
            "Approver",
            not_business_record
            if is_benchmark or is_template
            else authorization.get("authorized_by_name") or document.get("approved_by_name"),
            "Role / employee ID",
            not_business_record
            if is_benchmark or is_template
            else " / ".join(
                str(value)
                for value in (
                    authorization.get("authorized_by_role"),
                    authorization.get("authorized_by_employee_id"),
                )
                if value
            ),
        ),
        (
            "Authorization method",
            not_business_record
            if is_benchmark or is_template
            else authorization.get("authorization_method"),
            "Authorization status",
            not_business_record
            if is_benchmark or is_template
            else document.get("authorization_status"),
        ),
        (
            "Authorization timestamp",
            not_business_record
            if is_benchmark or is_template
            else _display_timestamp(authorization.get("authorized_at")),
            "Authorization evidence",
            not_business_record
            if is_benchmark or is_template
            else "Signature / seal recorded"
            if authorization.get("signature_data") or authorization.get("seal_data")
            else "Not recorded",
        ),
    )
    approval_status_row = authorization_section + 1
    for offset, (label_a, value_a, label_d, value_d) in enumerate(
        authorization_details,
        start=1,
    ):
        row = authorization_section + offset
        summary.merge_cells(start_row=row, start_column=2, end_row=row, end_column=3)
        summary.merge_cells(start_row=row, start_column=5, end_row=row, end_column=8)
        for address, value in (
            (f"A{row}", label_a),
            (f"B{row}", value_a),
            (f"D{row}", label_d),
            (f"E{row}", value_d),
        ):
            _set_text(summary, address, value)
            summary[address].border = thin_border
            summary[address].alignment = Alignment(vertical="center", wrap_text=True)
        for address in (f"A{row}", f"D{row}"):
            summary[address].fill = label_fill
            summary[address].font = Font(name="Aptos", size=9, bold=True, color=_TEXT_GREY)
    if not is_benchmark and not is_template:
        summary.conditional_formatting.add(
            f"B{approval_status_row}:C{approval_status_row}",
            FormulaRule(
                formula=[f'$B{approval_status_row}="Approved"'],
                fill=PatternFill("solid", fgColor=_PALE_GREEN),
                font=Font(color=_GREEN, bold=True),
            ),
        )
    image_row = authorization_section + len(authorization_details) + 2
    for column, title, image_data, mime_type in (
        ("A", "Applied employee signature", authorization.get("signature_data"), authorization.get("signature_mime_type")),
        ("E", "Applied company seal", authorization.get("seal_data"), authorization.get("seal_mime_type")),
    ):
        if not is_benchmark and not is_template and image_data and mime_type in {"image/png", "image/jpeg"}:
            _set_text(summary, f"{column}{image_row}", title)
            _add_image(summary, image_data, mime_type, f"{column}{image_row + 1}", max_width=210, max_height=75)

    data_sheet = workbook.create_sheet("Purchase Order Data")
    for column, header in enumerate(ORDER_HEADERS, start=1):
        _set_text(data_sheet, f"{get_column_letter(column)}1", header)
    order_values = (
        reviewed.get("purchase_order_number"),
        reviewed.get("purchase_order_date"),
        reviewed.get("buyer_customer_name"),
        reviewed.get("supplier_name"),
        reviewed.get("delivery_date"),
        reviewed.get("delivery_address"),
        reviewed.get("payment_terms"),
        currency,
        reviewed.get("subtotal"),
        reviewed.get("discount"),
        reviewed.get("tax"),
        reviewed.get("shipping_charges"),
        reviewed.get("grand_total"),
        document.get("approval_timestamp"),
        document.get("document_id"),
    )
    for column, value in enumerate(order_values, start=1):
        cell = data_sheet.cell(2, column)
        kind = (
            "date"
            if column in (2, 5)
            else "datetime"
            if column == 14
            else "number"
            if column in (9, 10, 11, 12, 13)
            else "text"
        )
        _write_value(cell, value, kind)
        if column in (9, 10, 11, 12, 13):
            cell.number_format = currency_format
    order_table = Table(displayName="PurchaseOrderHeader", ref=f"A1:O2")
    order_table.tableStyleInfo = TableStyleInfo(
        name="TableStyleMedium2", showFirstColumn=False, showLastColumn=False,
        showRowStripes=True, showColumnStripes=False,
    )
    data_sheet.add_table(order_table)
    data_items_start = 5
    for column, header in enumerate(LINE_ITEM_HEADERS, start=1):
        _set_text(data_sheet, f"{get_column_letter(column)}{data_items_start}", header)
    for row, item in enumerate(items, start=data_items_start + 1):
        values = (
            reviewed.get("purchase_order_number"),
            item.get("item_number"),
            item.get("product_description"),
            item.get("quantity"),
            item.get("unit_of_measurement"),
            item.get("unit_price"),
            item.get("line_amount"),
            currency,
        )
        for column, value in enumerate(values, start=1):
            cell = data_sheet.cell(row, column)
            _write_value(cell, value, "number" if column in (4, 6, 7) else "text")
            if column in (6, 7):
                cell.number_format = currency_format
            elif column == 4:
                cell.number_format = "#,##0.###"
    if items:
        data_items_end = data_items_start + len(items)
        item_table = Table(
            displayName="PurchaseOrderLines",
            ref=f"A{data_items_start}:H{data_items_end}",
        )
        item_table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium4",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        data_sheet.add_table(item_table)
    else:
        data_items_end = data_items_start + 1
        data_sheet.merge_cells(
            start_row=data_items_start + 1,
            start_column=1,
            end_row=data_items_start + 1,
            end_column=len(LINE_ITEM_HEADERS),
        )
        _set_text(data_sheet, f"A{data_items_start + 1}", "No product lines recorded.")
    data_sheet.freeze_panes = f"A{data_items_start + 1}"
    data_sheet.sheet_view.showGridLines = False
    for row in data_sheet.iter_rows():
        for cell in row:
            cell.font = Font(name="Aptos", size=10, color=_NAVY, bold=cell.row in (1, data_items_start))
            cell.alignment = Alignment(vertical="top", wrap_text=True)
    _style_table_header(data_sheet, 1, 1, len(ORDER_HEADERS))
    _style_table_header(data_sheet, data_items_start, 1, len(LINE_ITEM_HEADERS))

    analysis = workbook.create_sheet("Product Analysis")
    _style_report_title(analysis, 8, "PRODUCT ANALYSIS")
    _set_text(
        analysis,
        "A2",
        f"Purchase order: {reviewed.get('purchase_order_number') or ''}",
    )
    _set_text(analysis, "A4", "Product lines")
    _write_value(analysis["B4"], len(items), "number")
    _set_text(analysis, "D4", "Grand total")
    _write_value(analysis["E4"], reviewed.get("grand_total"), "number")
    analysis["E4"].number_format = currency_format
    _set_text(analysis, "G4", "Currency")
    _set_text(analysis, "H4", currency)
    for address in ("A4", "D4", "G4"):
        analysis[address].font = Font(bold=True, color=_TEXT_GREY)

    quantity_groups: dict[str, tuple[str, Decimal | None]] = {}
    for index, item in enumerate(items, start=1):
        raw_unit = item.get("unit_of_measurement")
        unit = str(raw_unit).strip() if raw_unit else ""
        key = unit.casefold() if unit else f"unspecified-{index}"
        label = unit or f"Unit not specified — line {index}"
        quantity = _decimal_or_text(item.get("quantity"))
        current = quantity_groups.get(key)
        if current is None:
            quantity_groups[key] = (
                label,
                quantity if isinstance(quantity, Decimal) else None,
            )
        elif isinstance(current[1], Decimal) and isinstance(quantity, Decimal):
            quantity_groups[key] = (current[0], current[1] + quantity)
        elif isinstance(quantity, Decimal):
            quantity_groups[key] = (current[0], quantity)

    _style_section(analysis, 6, 8, "QUANTITY BY UNIT")
    quantity_header_row = 7
    _set_text(analysis, f"A{quantity_header_row}", "Unit of measurement")
    _set_text(analysis, f"B{quantity_header_row}", "Total quantity")
    _style_table_header(analysis, quantity_header_row, 1, 2)
    for row, (unit, quantity) in enumerate(quantity_groups.values(), start=8):
        _write_literal(analysis.cell(row, 1), unit)
        _write_value(analysis.cell(row, 2), quantity, "number")
        analysis.cell(row, 2).number_format = "#,##0.###"
    quantity_end = max(quantity_header_row, 7 + len(quantity_groups))

    financial_start = quantity_end + 2
    _style_section(analysis, financial_start, 8, "FINANCIAL BREAKDOWN")
    for row, (label, value) in enumerate(financial_rows, start=financial_start + 1):
        _set_text(analysis, f"A{row}", label)
        _write_value(analysis[f"B{row}"], value, "number")
        analysis[f"B{row}"].number_format = currency_format
        if label == "Grand total":
            analysis[f"A{row}"].font = Font(bold=True, color=_GREEN)
            analysis[f"B{row}"].font = Font(bold=True, color=_GREEN)

    analysis_header_row = financial_start + len(financial_rows) + 2
    _style_section(analysis, analysis_header_row - 1, 8, "PRODUCT VALUE DISTRIBUTION")
    analysis_headers = (
        "Item number",
        "Product description",
        "Quantity",
        "Unit",
        "Unit price",
        "Line amount",
        "Share of subtotal",
        "Currency",
    )
    for column, header in enumerate(analysis_headers, start=1):
        _set_text(analysis, f"{get_column_letter(column)}{analysis_header_row}", header)
    _style_table_header(analysis, analysis_header_row, 1, 8)
    subtotal_value = _decimal_or_text(reviewed.get("subtotal"))
    for row, item in enumerate(items, start=analysis_header_row + 1):
        amount = _decimal_or_text(item.get("line_amount"))
        share = (
            float(amount / subtotal_value)
            if isinstance(amount, Decimal) and isinstance(subtotal_value, Decimal) and subtotal_value != 0
            else None
        )
        values = (
            item.get("item_number"),
            item.get("product_description"),
            item.get("quantity"),
            item.get("unit_of_measurement"),
            item.get("unit_price"),
            item.get("line_amount"),
            share,
            currency,
        )
        for column, value in enumerate(values, start=1):
            cell = analysis.cell(row, column)
            if column in (3, 5, 6, 7):
                _write_value(cell, value, "number")
                if column in (5, 6):
                    cell.number_format = currency_format
                elif column == 7:
                    cell.number_format = "0.0%"
                elif column == 3:
                    cell.number_format = "#,##0.###"
            else:
                _write_literal(cell, value)
            cell.border = thin_border
    if items:
        analysis_table = Table(
            displayName="ProductValueDistribution",
            ref=f"A{analysis_header_row}:H{analysis_header_row + len(items)}",
        )
        analysis_table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium4",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        analysis.add_table(analysis_table)
    else:
        analysis.merge_cells(
            start_row=analysis_header_row + 1,
            start_column=1,
            end_row=analysis_header_row + 1,
            end_column=8,
        )
        _set_text(
            analysis,
            f"A{analysis_header_row + 1}",
            "No product line values are available for analysis.",
        )

    chart_values = [
        _decimal_or_text(item.get("line_amount"))
        for item in items
    ]
    if any(isinstance(value, Decimal) and value != 0 for value in chart_values):
        chart = BarChart()
        chart.type = "bar"
        chart.style = 10
        chart.title = "Line item value"
        chart.y_axis.title = "Product"
        chart.x_axis.title = f"Amount ({currency or 'currency not specified'})"
        chart.x_axis.numFmt = currency_format
        chart.height = min(9, max(5, 3 + 0.25 * len(items)))
        chart.width = 14
        chart.add_data(
            Reference(analysis, min_col=6, min_row=analysis_header_row, max_row=analysis_header_row + len(items)),
            titles_from_data=True,
        )
        chart.set_categories(
            Reference(analysis, min_col=2, min_row=analysis_header_row + 1, max_row=analysis_header_row + len(items))
        )
        chart.legend = None
        from openpyxl.chart.label import DataLabelList

        chart.dLbls = DataLabelList()
        chart.dLbls.showVal = True
        chart.dLbls.numFmt = currency_format
        analysis.add_chart(
            chart,
            f"A{analysis_header_row + len(items) + 3}",
        )
    else:
        _set_text(
            analysis,
            f"A{analysis_header_row + max(len(items), 1) + 3}",
            "No non-zero line amounts are available to chart.",
        )

    audit = workbook.create_sheet("Validation and Audit")
    _style_report_title(audit, 8, "VALIDATION & AUDIT")
    processing_events = [
        event
        for event in document.get("document_events", [])
        if event.get("event_type") == "ai_processing_metadata"
    ]
    processing_details = (
        processing_events[0].get("details") or {}
        if processing_events
        else {}
    )
    if not isinstance(processing_details, Mapping):
        processing_details = {}
    provider = processing_details.get("provider")
    provider_display = {
        "ollama": "Local Qwen (Ollama)",
        "gemini": "Gemini emergency backup",
        "deterministic": "Deterministic extraction",
    }.get(str(provider or "").casefold(), provider or "Not recorded")
    status_display = (
        "Benchmark report — not an approved business record"
        if is_benchmark
        else "Blank template — not an approved business record"
        if is_template
        else document.get("status")
    )
    audit_values = (
        ("Report type", "Benchmark report" if is_benchmark else "Blank template" if is_template else "Approved purchase order"),
        ("Document filename", document.get("document_name")),
        ("Document reference", document.get("document_id")),
        ("Organization", document.get("organization_name")),
        ("Document revision", revision.get("revision_number")),
        ("Approval status", status_display),
        ("Validation checks passed", validation.get("checks_passed")),
        ("Blocking errors", validation.get("error_count")),
        ("Warnings", validation.get("warning_count")),
        (
            "Human review confirmation",
            "Confirmed for benchmark export"
            if is_benchmark
            else "Confirmed"
            if document.get("reviewed_by_user_id") or document.get("reviewed_by_name")
            else "Not recorded",
        ),
        ("Human reviewer", document.get("reviewed_by_name") or document.get("reviewed_by_user_id")),
        ("Reviewer role / employee ID", " / ".join(str(value) for value in (document.get("reviewed_by_role"), document.get("reviewed_by_employee_id")) if value)),
        ("Actual approver", authorization.get("authorized_by_name")),
        ("Approver role / employee ID", " / ".join(str(value) for value in (authorization.get("authorized_by_role"), authorization.get("authorized_by_employee_id")) if value)),
        ("Authorization status", "Not applicable" if is_benchmark or is_template else document.get("authorization_status")),
        ("Authorization method", "Not applicable" if is_benchmark or is_template else authorization.get("authorization_method")),
        ("Authorization timestamp", _display_timestamp(authorization.get("authorized_at"))),
        ("Processing method", provider_display),
        ("Processing duration (seconds)", document.get("ai_extraction_duration") or processing_details.get("duration_seconds")),
        ("Approval timestamp", _display_timestamp(document.get("approval_timestamp"))),
        ("User comment", document.get("user_comment") if document.get("include_user_comment") else None),
        ("Export timestamp (UTC)", _display_timestamp(export_timestamp)),
    )
    audit_header_row = 3
    _set_text(audit, f"A{audit_header_row}", "Audit field")
    _set_text(audit, f"B{audit_header_row}", "Recorded value")
    _style_table_header(audit, audit_header_row, 1, 2)
    audit_value_rows: dict[str, int] = {}
    for row, (label, value) in enumerate(audit_values, start=audit_header_row + 1):
        _set_text(audit, f"A{row}", label)
        cell = audit.cell(row, 2)
        if label in {"Validation checks passed", "Blocking errors", "Warnings", "Document revision", "Processing duration (seconds)"} and value is not None:
            _write_value(cell, value, "number")
        else:
            _write_literal(cell, value)
        audit_value_rows[label] = row
        if row % 2 == 0:
            for column in (1, 2):
                audit.cell(row, column).fill = PatternFill("solid", fgColor=_LIGHT_GREY)
    audit_table = Table(
        displayName="AuditSummary",
        ref=f"A{audit_header_row}:B{audit_header_row + len(audit_values)}",
    )
    audit_table.tableStyleInfo = TableStyleInfo(
        name="TableStyleMedium2",
        showFirstColumn=False,
        showLastColumn=False,
        showRowStripes=True,
        showColumnStripes=False,
    )
    audit.add_table(audit_table)
    approval_status_audit_row = audit_value_rows["Approval status"]
    if status_display == "Approved":
        audit.conditional_formatting.add(
            f"B{approval_status_audit_row}",
            FormulaRule(
                formula=[f'$B{approval_status_audit_row}="Approved"'],
                fill=PatternFill("solid", fgColor=_PALE_GREEN),
                font=Font(color=_GREEN, bold=True),
            ),
        )

    next_section = audit_header_row + len(audit_values) + 2
    if is_benchmark:
        _style_section(audit, next_section, 8, "BENCHMARK METRICS")
        benchmark_metrics = document.get("benchmark_metrics") or {}
        metric_definitions = (
            ("expected_field_count", "Expected fields", "Fields used as the accuracy denominator.", "number"),
            ("raw_correct_field_count", "Raw correct fields", "Correctly extracted before human review.", "number"),
            ("raw_incorrect_field_count", "Raw incorrect fields", "Incorrectly extracted before human review.", "number"),
            ("raw_missing_field_count", "Raw missing fields", "Expected fields absent from the raw extraction.", "number"),
            ("raw_accuracy", "Raw extraction accuracy", "Raw correct fields divided by expected fields.", "percent"),
            ("raw_exact_document_match", "Raw exact document match", "Whether every evaluated field matched before review.", "boolean"),
            ("final_correct_field_count", "Final correct fields", "Correct fields after human review.", "number"),
            ("final_incorrect_field_count", "Final incorrect fields", "Incorrect fields remaining after human review.", "number"),
            ("final_missing_field_count", "Final missing fields", "Expected fields still missing after human review.", "number"),
            ("final_accuracy", "Final reviewed accuracy", "Final correct fields divided by expected fields.", "percent"),
            ("final_exact_document_match", "Final exact document match", "Whether every evaluated field matched after review.", "boolean"),
            ("correction_count", "Correction count", "Number of fields changed by the human reviewer.", "number"),
            ("manual_entry_duration_seconds", "Manual entry duration (seconds)", "Measured manual entry time; not AI processing time.", "number"),
            ("pdf_reading_duration_seconds", "PDF reading duration (seconds)", "Time spent reading and validating the PDF.", "number"),
            ("ai_extraction_duration_seconds", "AI extraction duration (seconds)", "Model and extraction processing time only.", "number"),
            ("human_review_elapsed_duration_seconds", "Human review duration (seconds)", "Elapsed time for human review.", "number"),
            ("correction_duration_seconds", "Correction duration (seconds)", "Elapsed time spent correcting extracted fields.", "number"),
            ("approval_duration_seconds", "Approval duration (seconds)", "Elapsed time for the human approval step.", "number"),
            ("excel_generation_duration_seconds", "Excel generation duration (seconds)", "Elapsed time to generate the workbook.", "number"),
            ("total_end_to_end_duration_seconds", "AI end-to-end duration (seconds)", "AI extraction plus review, corrections, approval, and Excel generation.", "number"),
            ("measurement_source", "Measurement source", "How the duration was measured.", "text"),
            ("time_basis", "Time basis", "The timing basis used for comparisons.", "text"),
            ("processing_method", "Processing method", "Benchmark workflow being measured.", "text"),
            ("status", "Benchmark run status", "Recorded state of this benchmark run.", "text"),
            ("paired_manual_run_id", "Paired manual run", "Manual run paired with this AI-assisted run, when present.", "text"),
            ("idle_time_included", "Idle time included", "Whether elapsed-time measurements include idle time.", "boolean"),
            ("raw_exact_document_match", "Raw exact document match", "Whether raw extraction matched every expected field.", "boolean"),
            ("model_name", "Model", "Model recorded for this benchmark run.", "text"),
            ("model_loaded_before_run", "Model loaded before run", "Whether the model was already loaded before timing began.", "boolean"),
        )
        metric_header_row = next_section + 1
        for column, header in enumerate(("Metric", "Value", "Meaning"), start=1):
            _set_text(audit, f"{get_column_letter(column)}{metric_header_row}", header)
        _style_table_header(audit, metric_header_row, 1, 3)
        metric_rows = []
        seen_metrics: set[str] = set()
        for key, label, meaning, kind in metric_definitions:
            if key in seen_metrics or key not in benchmark_metrics:
                continue
            seen_metrics.add(key)
            value = benchmark_metrics.get(key)
            if value is None:
                continue
            row = metric_header_row + len(metric_rows) + 1
            _set_text(audit, f"A{row}", label)
            value_cell = audit.cell(row, 2)
            if kind == "number":
                _write_value(value_cell, value, "number")
                value_cell.number_format = "0.00" if "duration" in key else "0"
            elif kind == "percent":
                _write_value(value_cell, value, "number")
                value_cell.number_format = "0.0%"
            elif kind == "boolean":
                _write_literal(value_cell, "Yes" if value else "No")
            else:
                _write_literal(value_cell, value)
            _write_literal(audit.cell(row, 3), meaning)
            metric_rows.append(row)
        if metric_rows:
            metrics_table = Table(
                displayName="BenchmarkMetrics",
                ref=f"A{metric_header_row}:C{metric_rows[-1]}",
            )
            metrics_table.tableStyleInfo = TableStyleInfo(
                name="TableStyleMedium4",
                showFirstColumn=False,
                showLastColumn=False,
                showRowStripes=True,
                showColumnStripes=False,
            )
            audit.add_table(metrics_table)
        else:
            _set_text(audit, f"A{metric_header_row + 1}", "No benchmark metrics were recorded.")
        metric_end_row = metric_header_row + len(metric_rows)
        ollama_metrics = benchmark_metrics.get("ollama_metrics")
        if isinstance(ollama_metrics, Mapping) and ollama_metrics:
            ollama_start = metric_end_row + 2
            _style_section(audit, ollama_start, 8, "LOCAL MODEL PERFORMANCE")
            ollama_header_row = ollama_start + 1
            for column, header in enumerate(("Metric", "Value", "Meaning"), start=1):
                _set_text(audit, f"{get_column_letter(column)}{ollama_header_row}", header)
            _style_table_header(audit, ollama_header_row, 1, 3)
            performance_definitions = (
                ("model_load_seconds", "Model load duration (seconds)", "Time spent loading the local model."),
                ("prompt_evaluation_seconds", "Prompt evaluation duration (seconds)", "Time spent evaluating document text."),
                ("token_generation_seconds", "Token generation duration (seconds)", "Time spent generating structured output."),
                ("request_elapsed_seconds", "Model request duration (seconds)", "Elapsed time for the Ollama request."),
                ("server_total_seconds", "Server-reported duration (seconds)", "Total duration reported by the local model server."),
                ("wall_clock_seconds", "Total local inference duration (seconds)", "Total elapsed local inference time."),
                ("lock_wait_seconds", "Inference queue wait (seconds)", "Time waiting for the serialized local inference lock."),
                ("prompt_tokens", "Prompt tokens", "Number of input tokens reported by the model."),
                ("generated_tokens", "Generated tokens", "Number of output tokens reported by the model."),
            )
            performance_rows = []
            for key, label, meaning in performance_definitions:
                value = ollama_metrics.get(key)
                if value is None:
                    continue
                row = ollama_header_row + len(performance_rows) + 1
                _set_text(audit, f"A{row}", label)
                _write_value(audit.cell(row, 2), value, "number")
                audit.cell(row, 2).number_format = "0.00" if key.endswith("_seconds") else "0"
                _write_literal(audit.cell(row, 3), meaning)
                performance_rows.append(row)
            if performance_rows:
                performance_table = Table(
                    displayName="LocalModelPerformance",
                    ref=f"A{ollama_header_row}:C{performance_rows[-1]}",
                )
                performance_table.tableStyleInfo = TableStyleInfo(
                    name="TableStyleMedium4",
                    showFirstColumn=False,
                    showLastColumn=False,
                    showRowStripes=True,
                    showColumnStripes=False,
                )
                audit.add_table(performance_table)
            metric_end_row = ollama_header_row + max(len(performance_rows), 1)
        next_section = metric_end_row + 2

    _style_section(audit, next_section, 8, "VALIDATION CHECKS")
    _set_text(audit, f"A{next_section + 1}", "Validation status")
    _write_literal(audit[f"B{next_section + 1}"], validation.get("status"))
    _set_text(audit, f"D{next_section + 1}", "Checks passed")
    _write_value(audit[f"E{next_section + 1}"], validation.get("checks_passed"), "number")
    _set_text(audit, f"F{next_section + 1}", "Blocking errors")
    _write_value(audit[f"G{next_section + 1}"], validation.get("error_count"), "number")
    issue_header_row = next_section + 3
    issue_headers = (
        "Field",
        "Severity",
        "Problem",
        "Recommended correction",
        "Extracted value",
        "Expected value",
        "Field code",
    )
    for column, header in enumerate(issue_headers, start=1):
        _set_text(audit, f"{get_column_letter(column)}{issue_header_row}", header)
    _style_table_header(audit, issue_header_row, 1, len(issue_headers))
    issues = validation.get("issues") or []
    severity_names = {"error": "Blocking", "warning": "Warning", "info": "Information"}
    for row, issue in enumerate(issues, start=issue_header_row + 1):
        field_name = str(issue.get("field_name") or "")
        field_label = _FIELD_DISPLAY_LABELS.get(
            field_name,
            field_name.replace("_", " ").capitalize(),
        )
        if issue.get("line_number"):
            field_label = f"{field_label} — line {issue['line_number']}"
        values = (
            field_label,
            severity_names.get(str(issue.get("severity")), issue.get("severity")),
            issue.get("explanation"),
            issue.get("suggested_action"),
            issue.get("extracted_value"),
            issue.get("expected_value"),
            field_name,
        )
        for column, value in enumerate(values, start=1):
            _write_literal(audit.cell(row, column), value)
        if issue.get("severity") == "error":
            audit.cell(row, 2).fill = PatternFill("solid", fgColor=_ERROR_FILL)
        elif issue.get("severity") == "warning":
            audit.cell(row, 2).fill = PatternFill("solid", fgColor=_WARNING_FILL)
    if issues:
        first_issue_row = issue_header_row + 1
        last_issue_row = first_issue_row + len(issues) - 1
        issue_table = Table(
            displayName="ValidationIssues",
            ref=f"A{issue_header_row}:G{last_issue_row}",
        )
        issue_table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium4",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        audit.add_table(issue_table)
    else:
        no_issue_message = (
            "Blank template — validation has not been run."
            if is_template
            else "No validation issues were recorded."
        )
        audit.merge_cells(
            start_row=issue_header_row + 1,
            start_column=1,
            end_row=issue_header_row + 1,
            end_column=len(issue_headers),
        )
        _set_text(audit, f"A{issue_header_row + 1}", no_issue_message)

    original = document.get("original_ai_extraction") or {}
    if not isinstance(original, Mapping):
        original = {}
    comparison_rows = _field_comparison_rows(original, reviewed)
    comparison_start = issue_header_row + max(len(issues), 1) + 3
    _style_section(audit, comparison_start, 8, "ORIGINAL EXTRACTION AND REVIEWED VALUES")
    comparison_header_row = comparison_start + 1
    comparison_headers = (
        "Field",
        "Original extracted value",
        "Reviewed value",
        "Corrected?",
    )
    for column, header in enumerate(comparison_headers, start=1):
        _set_text(audit, f"{get_column_letter(column)}{comparison_header_row}", header)
    _style_table_header(audit, comparison_header_row, 1, 4)
    for row, values in enumerate(comparison_rows, start=comparison_header_row + 1):
        for column, value in enumerate(values, start=1):
            _write_literal(audit.cell(row, column), value)
    if comparison_rows:
        comparison_table = Table(
            displayName="ExtractedReviewedValues",
            ref=f"A{comparison_header_row}:D{comparison_header_row + len(comparison_rows)}",
        )
        comparison_table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium2",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        audit.add_table(comparison_table)
    else:
        _set_text(
            audit,
            f"A{comparison_header_row + 1}",
            "Original extraction details are not available.",
        )

    correction_start = comparison_header_row + max(len(comparison_rows), 1) + 3
    _style_section(audit, correction_start, 8, "CORRECTION HISTORY")
    correction_header_row = correction_start + 1
    correction_headers = (
        "Field",
        "Line",
        "Original value",
        "Corrected value",
        "Correction timestamp",
    )
    for column, header in enumerate(correction_headers, start=1):
        _set_text(audit, f"{get_column_letter(column)}{correction_header_row}", header)
    _style_table_header(audit, correction_header_row, 1, len(correction_headers))
    for row, correction in enumerate(corrections, start=correction_header_row + 1):
        field_name = str(correction.get("field_name") or "")
        values = (
            _FIELD_DISPLAY_LABELS.get(field_name, field_name.replace("_", " ").capitalize()),
            correction.get("line_number"),
            correction.get("original_value"),
            correction.get("corrected_value"),
            _display_timestamp(correction.get("timestamp")),
        )
        for column, value in enumerate(values, start=1):
            if column == 2 and value is not None:
                _write_value(audit.cell(row, column), value, "number")
            else:
                _write_literal(audit.cell(row, column), value)
    if corrections:
        correction_table = Table(
            displayName="CorrectionHistory",
            ref=f"A{correction_header_row}:E{correction_header_row + len(corrections)}",
        )
        correction_table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium4",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        audit.add_table(correction_table)
    else:
        _set_text(audit, f"A{correction_header_row + 1}", "No field corrections were recorded.")

    event_start = correction_header_row + max(len(corrections), 1) + 3
    _style_section(audit, event_start, 8, "DOCUMENT AUDIT HISTORY")
    event_headers = ("Timestamp", "Event", "Technical event code", "Actor", "Record details")
    for column, header in enumerate(event_headers, start=1):
        _set_text(audit, f"{get_column_letter(column)}{event_start + 1}", header)
    _style_table_header(audit, event_start + 1, 1, len(event_headers))
    document_events = document.get("document_events", [])
    for row, event in enumerate(document_events, start=event_start + 2):
        event_type = str(event.get("event_type") or "")
        details = event.get("details") or {}
        if not isinstance(details, Mapping):
            details = {}
        detail_text = "; ".join(
            f"{key.replace('_', ' ').capitalize()}: {value}"
            for key, value in details.items()
            if value not in (None, "", [], {})
        )
        values = (
            _display_timestamp(event.get("occurred_at")),
            _EVENT_DISPLAY_LABELS.get(
                event_type,
                event_type.replace("_", " ").capitalize(),
            ),
            event_type,
            event.get("user_name"),
            detail_text,
        )
        for column, value in enumerate(values, start=1):
            _write_literal(audit.cell(row, column), value)
            audit.cell(row, column).border = thin_border
    if document_events:
        events_table = Table(
            displayName="DocumentAuditHistory",
            ref=f"A{event_start + 1}:E{event_start + len(document_events) + 1}",
        )
        events_table.tableStyleInfo = TableStyleInfo(
            name="TableStyleMedium2",
            showFirstColumn=False,
            showLastColumn=False,
            showRowStripes=True,
            showColumnStripes=False,
        )
        audit.add_table(events_table)
    else:
        _set_text(audit, f"A{event_start + 2}", "No document audit events were recorded.")
    for sheet in (summary, data_sheet, analysis, audit):
        for column_cells in sheet.columns:
            column_index = column_cells[0].column
            values = [str(cell.value or "") for cell in column_cells]
            width = min(max(max((len(value) for value in values), default=0) + 2, 12), 42)
            sheet.column_dimensions[get_column_letter(column_index)].width = width
    for column, width in {
        "A": 17,
        "B": 18,
        "C": 30,
        "D": 14,
        "E": 22,
        "F": 20,
        "G": 21,
        "H": 27,
    }.items():
        summary.column_dimensions[column].width = width
    for column, width in {
        "A": 22,
        "B": 36,
        "C": 14,
        "D": 19,
        "E": 23,
        "F": 25,
        "G": 20,
        "H": 14,
    }.items():
        analysis.column_dimensions[column].width = width
    for column, width in {
        "A": 24,
        "B": 18,
        "C": 32,
        "D": 15,
        "E": 20,
        "F": 42,
        "G": 20,
        "H": 13,
        "I": 26,
        "J": 26,
        "K": 26,
        "L": 26,
        "M": 26,
        "N": 25,
        "O": 38,
    }.items():
        data_sheet.column_dimensions[column].width = width
    for column, width in {
        "A": 30,
        "B": 32,
        "C": 38,
        "D": 40,
        "E": 42,
        "F": 28,
        "G": 24,
        "H": 18,
    }.items():
        audit.column_dimensions[column].width = width
    summary.freeze_panes = f"A{line_header_row + 1}"
    data_sheet.freeze_panes = f"A{data_items_start + 1}"
    analysis.freeze_panes = f"A{analysis_header_row + 1}"
    audit.freeze_panes = "A4"
    if not items:
        summary.auto_filter.ref = f"A{line_header_row}:H{line_header_row}"
        analysis.auto_filter.ref = f"A{analysis_header_row}:H{analysis_header_row}"
    _apply_print_setup(summary, f"A1:H{image_row + 6}")
    if len(items) > 10:
        summary.page_setup.fitToHeight = 0
    _apply_print_setup(
        data_sheet,
        f"A1:O{max(data_items_end, 2)}",
    )
    _apply_print_setup(
        analysis,
        f"A1:H{analysis_header_row + max(len(items), 1) + 25}",
    )
    analysis.page_setup.fitToHeight = 0
    _apply_print_setup(audit, f"A1:H{max(audit.max_row, 4)}")
    audit.page_setup.fitToHeight = 0
    for sheet in (summary, data_sheet, analysis, audit):
        sheet.sheet_view.showGridLines = False
        for row in sheet.iter_rows():
            for cell in row:
                if cell.value is not None and cell.row != 1 and not cell.font.name:
                    cell.font = Font(name="Aptos", size=10, color=_NAVY)
                if cell.value is not None:
                    cell.alignment = Alignment(vertical="top", wrap_text=True)
    workbook.properties.title = (
        "DocuFlow AI benchmark report"
        if is_benchmark
        else "DocuFlow AI blank purchase order template"
        if is_template
        else "Approved purchase order"
    )
    workbook.properties.subject = (
        f"{summary_title} {reviewed.get('purchase_order_number') or ''}".strip()
    )
    workbook.properties.creator = "DocuFlow AI"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def _build_workbook(document: Mapping[str, Any]) -> bytes:
    revision = document["current_revision"]
    reviewed = revision["reviewed_data"]
    items = reviewed.get("line_items") or []
    corrections = document.get("corrections", [])
    revision_corrections = [
        item
        for item in corrections
        if item.get("revision_id") == revision["revision_id"]
    ]

    workbook = Workbook()
    order_sheet = workbook.active
    order_sheet.title = "Purchase Order"
    order_sheet.append(ORDER_HEADERS)
    order_values = (
        reviewed.get("purchase_order_number"),
        reviewed.get("purchase_order_date"),
        reviewed.get("buyer_customer_name"),
        reviewed.get("supplier_name"),
        reviewed.get("delivery_date"),
        reviewed.get("delivery_address"),
        reviewed.get("payment_terms"),
        reviewed.get("currency"),
        reviewed.get("subtotal"),
        reviewed.get("discount"),
        reviewed.get("tax"),
        reviewed.get("shipping_charges"),
        reviewed.get("grand_total"),
        document.get("approval_timestamp"),
        document.get("document_id"),
    )
    order_sheet.append([""] * len(ORDER_HEADERS))
    for column, value in enumerate(order_values, start=1):
        kind = (
            "date"
            if column in (2, 5)
            else "number"
            if column in (9, 10, 11, 12, 13)
            else "text"
        )
        _write_value(order_sheet.cell(2, column), value, kind)
    _style_sheet(order_sheet)

    line_sheet = workbook.create_sheet("Product Items")
    line_sheet.append(LINE_ITEM_HEADERS)
    for item in items:
        line_sheet.append([""] * len(LINE_ITEM_HEADERS))
        row_index = line_sheet.max_row
        line_values = (
            reviewed.get("purchase_order_number"),
            item.get("item_number"),
            item.get("product_description"),
            item.get("quantity"),
            item.get("unit_of_measurement"),
            item.get("unit_price"),
            item.get("line_amount"),
            reviewed.get("currency"),
        )
        for column, value in enumerate(line_values, start=1):
            cell = line_sheet.cell(row_index, column)
            if column in (4, 6, 7):
                _write_value(cell, value, "number")
            else:
                _write_literal(cell, value)
    _style_sheet(line_sheet)

    summary_sheet = workbook.create_sheet("Review Summary")
    summary_sheet.append(SUMMARY_HEADERS)
    validation = revision.get("validation_summary") or {}
    validation_summary = (
        f"{int(validation.get('error_count') or 0)} blocking issue(s), "
        f"{int(validation.get('warning_count') or 0)} warning(s)"
    )
    corrected_fields = {
        (item.get("field_name"), item.get("line_number"))
        for item in revision_corrections
    }
    summary_sheet.append(
        [
            document.get("document_name"),
            document.get("document_id"),
            "Approved",
            revision.get("revision_number"),
            validation_summary,
            len(corrected_fields),
            document.get("ai_extraction_duration"),
            document.get("approval_timestamp"),
            document.get("organization_name"),
            document.get("organization_code"),
            document.get("uploaded_by_name"),
            document.get("uploaded_by_employee_id"),
            (document.get("authorization") or {}).get("authorized_by_name"),
            (document.get("authorization") or {}).get("authorized_by_employee_id"),
            (document.get("authorization") or {}).get("authorization_method"),
            document.get("authorization_status"),
            (document.get("authorization") or {}).get("authorized_at"),
            document.get("user_comment") if document.get("include_user_comment") else None,
        ]
    )
    for cell in summary_sheet[2]:
        _write_literal(cell, cell.value)
    summary_sheet.cell(2, 4).value = int(revision.get("revision_number") or 1)
    summary_sheet.cell(2, 6).value = len(corrected_fields)
    duration_cell = summary_sheet.cell(2, 7)
    if document.get("ai_extraction_duration") is not None:
        duration_cell.value = float(document["ai_extraction_duration"])
        duration_cell.number_format = "0.00"
    authorization = document.get("authorization") or {}
    image_row = 5
    for column, title, data in (
        ("A", "Applied employee signature", authorization.get("signature_data")),
        ("E", "Applied company seal", authorization.get("seal_data")),
    ):
        if not data:
            continue
        summary_sheet[f"{column}{image_row}"] = title
        image = WorkbookImage(BytesIO(data))
        scale = min(220 / max(image.width, 1), 100 / max(image.height, 1), 1)
        image.width *= scale
        image.height *= scale
        image.anchor = f"{column}{image_row + 1}"
        summary_sheet.add_image(image)
    _style_sheet(summary_sheet)

    workbook.properties.title = "DocuFlow AI approved purchase order"
    workbook.properties.subject = (
        f"Approved purchase order {reviewed.get('purchase_order_number') or ''}"
    )
    workbook.properties.creator = "DocuFlow AI"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def create_excel_workbook(
    document_id: str,
    database_path: str | Path | None = None,
    *,
    organization_id: str | None = None,
    exported_by_user_id: str | None = None,
    include_comment: bool = False,
) -> bytes:
    """Generate an .xlsx only from the latest, currently approved revision."""
    document = get_document(
        document_id, database_path, organization_id=organization_id
    )
    if document is None:
        raise DocumentNotFoundError(f"Document {document_id!r} was not found.")
    revision = document.get("current_revision")
    if (
        document.get("status") != "Approved"
        or revision is None
        or document.get("current_revision_id") != document.get("approved_revision_id")
        or revision.get("revision_id") != document.get("approved_revision_id")
        or revision.get("status") != "Approved"
        or document.get("approved_revision") != revision.get("reviewed_data")
    ):
        raise ExportNotAllowedError(
            "Approve the current revision before creating an Excel workbook."
        )
    validation = revision.get("validation_summary") or {}
    if int(validation.get("error_count") or 0) > 0:
        raise ExportNotAllowedError(
            "Resolve blocking validation issues before creating an Excel workbook."
        )
    current_validation = validate_order(
        revision.get("reviewed_data") or {},
        document_hash=document.get("document_hash"),
    )
    if current_validation.errors:
        issue = current_validation.errors[0]
        raise ExportNotAllowedError(
            "Resolve the blocking "
            f"{issue.field_name.replace('_', ' ')} issue before creating an Excel workbook: "
            f"{issue.explanation}"
        )
    revision["validation_summary"] = {
        "status": current_validation.status,
        "checks_passed": current_validation.checks_passed,
        "error_count": len(current_validation.errors),
        "warning_count": len(current_validation.warnings),
        "issues": [issue.__dict__ for issue in current_validation.issues],
    }
    authorization = current_document_authorization(
        document_id,
        database_path,
        organization_id=organization_id,
    )
    if (
        authorization is None
        or authorization.get("status") != "authorized"
        or authorization.get("revision_id") != revision.get("revision_id")
    ):
        raise ExportNotAllowedError(
            "Authorize the current revision before creating an Excel workbook."
        )
    document["authorization"] = authorization or {}
    document["authorization_status"] = (
        "Authorized"
        if authorization and authorization.get("status") == "authorized"
        else "Revoked"
        if authorization and authorization.get("status") == "revoked"
        else "Pending Authorization"
    )
    document["include_user_comment"] = include_comment
    if not include_comment:
        document["user_comment"] = None

    document["document_events"] = get_document_events(
        organization_id=str(document.get("organization_id") or ""),
        document_id=document_id,
        limit=500,
        database_path=database_path,
    )
    document["include_user_comment"] = include_comment
    if not include_comment:
        document["user_comment"] = None
    workbook_bytes = _build_enterprise_workbook(document)
    try:
        record_excel_generated(
            document_id=document_id,
            revision_id=str(revision["revision_id"]),
            byte_count=len(workbook_bytes),
            organization_id=organization_id,
            exported_by_user_id=exported_by_user_id,
            database_path=database_path,
        )
    except ApprovalError as exc:
        raise ExportNotAllowedError(str(exc)) from exc
    return workbook_bytes


def create_blank_purchase_order_template(line_item_count: int = 1) -> bytes:
    """Build a blank workbook using the same fields as an approved order export."""
    if isinstance(line_item_count, bool) or not isinstance(line_item_count, int):
        raise ValueError("The line item count must be an integer.")
    if not 0 <= line_item_count <= 100:
        raise ValueError("The line item count must be between zero and 100.")
    blank_items = [{} for _ in range(line_item_count)]
    return _build_enterprise_workbook(
        {
            "document_id": "TEMPLATE",
            "document_name": "Blank purchase order template",
            "workbook_kind": "template",
            "organization_name": "Organization",
            "organization_code": "",
            "status": "Template",
            "authorization_status": "Not applicable",
            "approval_timestamp": None,
            "corrections": [],
            "document_events": [],
            "current_revision": {
                "revision_id": "template",
                "revision_number": 0,
                "reviewed_data": {"line_items": blank_items},
                "validation_summary": {
                    "status": "not_run",
                    "error_count": 0,
                    "warning_count": 0,
                    "checks_passed": 0,
                    "issues": [],
                },
            },
            "authorization": {},
        }
    )


def create_benchmark_workbook(
    *,
    run_id: str,
    document_name: str,
    reviewed_data: Mapping[str, Any],
    corrections: list[Mapping[str, Any]],
    approval_timestamp: str,
    ai_extraction_duration: float,
    approval_confirmed: bool,
    warnings_acknowledged: bool = False,
    benchmark_metrics: Mapping[str, Any] | None = None,
) -> bytes:
    """Create the benchmark workbook only after the reviewer approves the fields."""
    if not approval_confirmed:
        raise ExportNotAllowedError("Approve the reviewed benchmark before exporting.")
    validation = validate_order(reviewed_data)
    if validation.errors:
        raise ExportNotAllowedError(
            "Resolve blocking validation issues before creating the benchmark workbook."
        )
    if validation.warnings and not warnings_acknowledged:
        raise ExportNotAllowedError(
            "Review and acknowledge validation warnings before exporting."
        )
    revision_id = f"benchmark-{run_id}"
    issue_list = [
        {
            "field_name": issue.field_name,
            "severity": issue.severity,
            "explanation": issue.explanation,
            "suggested_action": issue.suggested_action,
            "extracted_value": issue.extracted_value,
            "expected_value": issue.expected_value,
        }
        for issue in validation.issues
    ]
    metrics = dict(benchmark_metrics or {})
    original_extraction = metrics.get("raw_extraction")
    return _build_enterprise_workbook(
        {
            "document_id": run_id,
            "document_name": document_name,
            "workbook_kind": "benchmark",
            "approval_timestamp": approval_timestamp,
            "ai_extraction_duration": ai_extraction_duration,
            "organization_name": "DocuFlow AI Benchmark",
            "organization_code": "BENCHMARK",
            "status": "Benchmark Reviewed",
            "authorization_status": "Not applicable",
            "reviewed_by_name": None,
            "reviewed_by_role": None,
            "reviewed_by_employee_id": None,
            "original_ai_extraction": (
                original_extraction
                if isinstance(original_extraction, Mapping)
                else {}
            ),
            "benchmark_metrics": metrics,
            "corrections": [
                {**dict(correction), "revision_id": revision_id}
                for correction in corrections
            ],
            "document_events": [],
            "current_revision": {
                "revision_id": revision_id,
                "revision_number": 1,
                "reviewed_data": dict(reviewed_data),
                "validation_summary": {
                    "status": validation.status,
                    "error_count": len(validation.errors),
                    "warning_count": len(validation.warnings),
                    "checks_passed": validation.checks_passed,
                    "issues": issue_list,
                },
            },
            "authorization": {
                "status": "authorized",
                "authorized_by_name": "Human benchmark reviewer",
                "authorized_by_employee_id": "BENCHMARK-HUMAN",
                "authorized_by_role": "Benchmark reviewer",
                "authorization_method": "benchmark_human_review",
                "authorized_at": approval_timestamp,
            },
        }
    )


__all__ = [
    "ExportNotAllowedError",
    "create_benchmark_workbook",
    "create_blank_purchase_order_template",
    "create_excel_workbook",
]
