from pathlib import Path
from unittest.mock import patch

from modules.ai_engine import (
    ExtractionResult,
    OLLAMA_MODEL,
    PurchaseOrder,
    _is_complete_local_extraction,
    _purchase_order_from_local_fields,
    extract_purchase_order,
)
from modules.benchmark import compare_sample_extraction, load_expected_extractions
from modules.local_parser import parse_purchase_order_text
from modules.pdf_reader import read_pdf_document


COMPLETE_ORDER_TEXT = """\
PURCHASE ORDER
PO Number: PO-TEST-7281
Order date: 2026-11-02    Delivery date: 2026-11-18
BUYER
Juniper Retail
SUPPLIER
Harbor Supply
Ship to: Juniper Retail, 12 Market Street
Currency: USD | Payment terms: Net 30 days
Item
Product description
Qty
Unit
Unit price
Amount
1
Cotton towels
12
PCS
5.00
60.00
Subtotal
60.00
Discount
0.00
Tax
4.80
Shipping
2.00
Grand total (USD)
66.80
"""


def test_complete_labelled_order_is_extracted_without_local_ai() -> None:
    stages: list[str] = []

    result = extract_purchase_order(
        COMPLETE_ORDER_TEXT,
        on_stage=stages.append,
    )

    assert result.model == "PyMuPDF deterministic text parser"
    assert result.performance is None
    assert result.ai_processing_seconds == 0
    assert result.purchase_order.purchase_order_number == "PO-TEST-7281"
    assert result.purchase_order.buyer_customer_name == "Juniper Retail"
    assert result.purchase_order.supplier_name == "Harbor Supply"
    assert result.purchase_order.delivery_date == "2026-11-18"
    assert result.purchase_order.line_items[0].line_amount == 60
    assert result.purchase_order.grand_total == 66.8
    assert _is_complete_local_extraction(result.purchase_order)
    assert stages == ["Extracting purchase order fields"]


def test_complete_local_extraction_does_not_depend_on_ai_timeout_configuration(
    monkeypatch,
) -> None:
    monkeypatch.setenv("DOCUFLOW_OLLAMA_TIMEOUT_SECONDS", "invalid")
    with patch(
        "modules.ai_engine._extract_with_ollama",
        side_effect=AssertionError("A complete local extraction must not call Ollama."),
    ):
        result = extract_purchase_order(COMPLETE_ORDER_TEXT)

    assert _is_complete_local_extraction(result.purchase_order)


def test_incomplete_table_layout_is_parsed_conservatively() -> None:
    text = """\
Order Request
Reference: ORDER-ALPHA-9
Ship to: West Warehouse
ITEM / DETAILS / QUANTITY / RATE / EXTENDED
K8 | Steel hinge set | 6 units | USD 2.50 | USD 15.00
Order total
USD 15.00
"""

    fields = parse_purchase_order_text(text)
    purchase_order = _purchase_order_from_local_fields(fields)

    assert purchase_order.purchase_order_number == "ORDER-ALPHA-9"
    assert purchase_order.delivery_address == "West Warehouse"
    assert purchase_order.line_items[0].model_dump() == {
            "item_number": "K8",
            "product_name": "Steel hinge set",
            "quantity": 6,
            "unit_of_measurement": "units",
            "unit_price": 2.5,
            "line_amount": 15,
        }
    assert not _is_complete_local_extraction(purchase_order)


def test_empty_supplier_stays_missing_and_unlabeled_item_fields_stay_missing() -> None:
    text = """\
PURCHASE ORDER
PO Number: VRL-PO-2026-103
Buyer: VRL Global Exports
Supplier:
Delivery Address: Bengaluru, Karnataka, India
Currency: INR
Item
Quantity
Unit Price
Amount
Cotton Shirts
100
500
50000
Denim Jeans
50
800
40000
"""

    fields = parse_purchase_order_text(text)

    assert fields.get("supplier_name") is None
    assert fields["delivery_address"] == "Bengaluru, Karnataka, India"
    assert fields["line_items"] == [
        {
            "item_number": None,
            "product_name": "Cotton Shirts",
            "quantity": 100,
            "unit_of_measurement": None,
            "unit_price": 500,
            "line_amount": 50000,
        },
        {
            "item_number": None,
            "product_name": "Denim Jeans",
            "quantity": 50,
            "unit_of_measurement": None,
            "unit_price": 800,
            "line_amount": 40000,
        },
    ]


def test_empty_amount_does_not_consume_the_following_labeled_amount() -> None:
    fields = parse_purchase_order_text(
        "PO Number: PO-EMPTY-4\n"
        "Subtotal:\n"
        "Discount: 12.50\n"
        "Grand Total: 100.00"
    )

    assert fields.get("subtotal") is None
    assert fields["discount"] == 12.5
    assert fields["grand_total"] == 100


def test_unfamiliar_bundled_layout_falls_back_and_keeps_local_table_values() -> None:
    sample_name = "po_02_alternate_layout.pdf"
    sample_path = Path(__file__).resolve().parents[1] / "sample_data" / sample_name
    text = read_pdf_document(sample_path.read_bytes()).text
    expected = load_expected_extractions()[sample_name]
    ai_result = ExtractionResult(
        purchase_order=PurchaseOrder.model_validate(expected),
        processing_seconds=0.1,
        model=OLLAMA_MODEL,
    )

    with patch(
        "modules.ai_engine._extract_with_ollama",
        return_value=ai_result,
    ) as ollama:
        result = extract_purchase_order(text)

    comparison = compare_sample_extraction(sample_name, result.purchase_order.model_dump())
    assert comparison.exact_document_match
    assert comparison.accuracy == 1
    assert result.purchase_order.line_items[0].product_name == (
        "Brass cabinet knob - brushed finish"
    )
    assert result.purchase_order.purchase_order_number == "BW-8002"
    assert result.ai_processing_seconds > 0
    ollama.assert_called_once()
