from pathlib import Path

import pymupdf

SAMPLE_DIR = Path(__file__).resolve().parent
PAGE_WIDTH = 595
PAGE_HEIGHT = 842
NAVY = (0.08, 0.13, 0.23)
BLUE = (0.24, 0.34, 0.80)
GREY = (0.35, 0.39, 0.45)
LIGHT = (0.93, 0.95, 0.98)


def _text(
    page: pymupdf.Page,
    point: tuple[float, float],
    value: str,
    *,
    size: float = 10,
    color: tuple[float, float, float] = NAVY,
    font: str = "helv",
) -> None:
    page.insert_text(point, value, fontsize=size, color=color, fontname=font)


def _base_page(title: str) -> pymupdf.Page:
    document = pymupdf.open()
    page = document.new_page(width=PAGE_WIDTH, height=PAGE_HEIGHT)
    page.draw_rect(pymupdf.Rect(0, 0, PAGE_WIDTH, 8), color=BLUE, fill=BLUE)
    _text(page, (38, 35), "FICTIONAL SAMPLE - NOT FOR PAYMENT", size=8, color=BLUE, font="hebo")
    _text(page, (38, 76), title, size=23, font="hebo")
    return page


def _finish(page: pymupdf.Page, filename: str) -> None:
    _text(
        page,
        (38, 812),
        "Training example only. All businesses, addresses and purchase orders are fictional.",
        size=7,
        color=GREY,
    )
    document = page.parent
    document.save(SAMPLE_DIR / filename, garbage=4, deflate=True)
    document.close()


def _standard_purchase_order() -> None:
    page = _base_page("PURCHASE ORDER")
    _text(page, (420, 73), "GF-PO-1001", size=12, color=BLUE, font="hebo")
    _text(page, (38, 111), "Order date: 2026-04-12")
    _text(page, (315, 111), "Delivery date: 2026-05-10")
    _text(page, (38, 150), "BUYER")
    _text(page, (315, 150), "SUPPLIER")
    _text(page, (38, 169), "Northstar Outfitters", font="hebo")
    _text(page, (38, 185), "18 Harbour Lane")
    _text(page, (38, 201), "Bristol BS1 4AA, United Kingdom")
    _text(page, (38, 218), "Ship to: 18 Harbour Lane, Bristol BS1 4AA, United Kingdom", size=8)
    _text(page, (315, 169), "Alder and Pine Export Ltd", font="hebo")
    _text(page, (315, 185), "6 Willow Trade Park")
    _text(page, (315, 201), "Bath BA1 2CD, United Kingdom")
    page.draw_rect(pymupdf.Rect(38, 249, 557, 276), color=LIGHT, fill=LIGHT)
    headers = ((46, "ITEM"), (92, "DESCRIPTION"), (353, "QTY"), (402, "UNIT"), (453, "PRICE"), (510, "AMOUNT"))
    for x, label in headers:
        _text(page, (x, 267), label, size=8, color=NAVY, font="hebo")
    rows = (
        ("10", "Linen table runner, natural, 180 cm", "120", "pcs", "8.50", "1,020.00"),
        ("20", "Cotton cushion cover, navy, 45 x 45 cm", "80", "pcs", "6.25", "500.00"),
    )
    for index, row in enumerate(rows):
        y = 305 + index * 36
        for (x, _), value in zip(headers, row):
            _text(page, (x, y), value, size=8)
        page.draw_line((38, y + 11), (557, y + 11), color=LIGHT, width=0.6)
    _text(page, (38, 399), "Payment terms: Net 30 days")
    _text(page, (383, 399), "Currency: EUR")
    totals = (("Subtotal", "1,520.00"), ("Discount", "20.00"), ("Tax", "300.00"),
              ("Shipping", "45.00"), ("GRAND TOTAL", "1,845.00"))
    for index, (label, amount) in enumerate(totals):
        y = 448 + index * 25
        _text(page, (398, y), label, size=10, font="hebo" if label == "GRAND TOTAL" else "helv")
        _text(page, (500, y), amount, size=10, font="hebo" if label == "GRAND TOTAL" else "helv")
    _finish(page, "po_01_standard.pdf")


def _alternate_layout() -> None:
    page = _base_page("ORDER REQUEST")
    _text(page, (38, 111), "Reference BW-8002")
    _text(page, (38, 130), "Placed on: September 3, 2026")
    _text(page, (38, 149), "Deliver by: 12 Sep 2026")
    _text(page, (38, 186), "Ship to: Bluewater Home Goods, 4 Mill Yard, Leeds LS1 2AB, United Kingdom")
    _text(page, (38, 205), "Vendor: Meridian Components")
    _text(page, (38, 224), "Terms: Payment due 14 days after invoice")
    _text(page, (38, 265), "ITEM DETAIL / QUANTITY / UNIT / RATE / EXTENDED", size=9, font="hebo")
    _text(page, (38, 298), "A1 | Brass cabinet knob - brushed finish | 240 pieces | GBP 2.40 | GBP 576.00", size=9)
    _text(page, (38, 334), "B7 | Hinge set, concealed, soft-close | 120 sets | GBP 4.10 | GBP 492.00", size=9)
    page.draw_line((38, 360), (557, 360), color=LIGHT, width=1)
    _text(page, (380, 397), "Net goods amount")
    _text(page, (500, 397), "GBP 1,068.00")
    _text(page, (380, 423), "Order total")
    _text(page, (500, 423), "GBP 1,068.00", font="hebo")
    _finish(page, "po_02_alternate_layout.pdf")


def _missing_information() -> None:
    page = _base_page("PURCHASE ORDER")
    _text(page, (38, 112), "Reference: PC-4310")
    _text(page, (38, 132), "Issued: 10 October 2026")
    _text(page, (38, 170), "Supplier: Pinecone Packaging Co.")
    _text(page, (38, 190), "Deliver to: 22 Orchard Road, Cork T12 XY44, Ireland")
    _text(page, (38, 210), "Buyer name:")
    _text(page, (38, 230), "Required delivery date:")
    _text(page, (38, 250), "Payment terms:")
    _text(page, (38, 297), "1 | Recycled shipping carton, medium | 500 pcs | EUR 0.66 | EUR 330.00", size=9)
    _text(page, (38, 360), "Order total: EUR 330.00")
    _finish(page, "po_03_missing_information.pdf")


def _incorrect_total() -> None:
    page = _base_page("PURCHASE ORDER")
    _text(page, (38, 112), "PO number: IT-5090")
    _text(page, (315, 112), "Date: 04 November 2026")
    _text(page, (38, 150), "Buyer: Maple Street Retail")
    _text(page, (315, 150), "Supplier: Juniper Works")
    _text(page, (38, 181), "Deliver to: 9 Foundry Walk, York YO1 7AA, United Kingdom")
    _text(page, (38, 212), "Delivery date: 20 November 2026")
    _text(page, (38, 243), "Terms: Net 15     Currency: GBP")
    _text(page, (38, 294), "01  Oak shelf bracket, black       10 pairs x GBP 9.00       GBP 90.00", size=9)
    _text(page, (38, 328), "02  Wall anchor kit, masonry          4 kits x GBP 15.00      GBP 60.00", size=9)
    page.draw_line((350, 367), (557, 367), color=LIGHT, width=1)
    _text(page, (385, 394), "Subtotal")
    _text(page, (506, 394), "150.00")
    _text(page, (385, 420), "Discount")
    _text(page, (506, 420), "0.00")
    _text(page, (385, 446), "Tax")
    _text(page, (506, 446), "15.00")
    _text(page, (385, 472), "Shipping")
    _text(page, (506, 472), "5.00")
    _text(page, (385, 508), "GRAND TOTAL")
    _text(page, (506, 508), "199.00", font="hebo")
    _finish(page, "po_04_incorrect_total.pdf")


def _export_order() -> None:
    page = _base_page("EXPORT PURCHASE ORDER")
    page.draw_rect(pymupdf.Rect(38, 100, 557, 151), color=LIGHT, fill=LIGHT)
    _text(page, (50, 121), "CH-7201", size=13, font="hebo")
    _text(page, (50, 140), "Order date 18 Nov 2026       Delivery 12 Dec 2026       Currency USD", size=9)
    _text(page, (38, 188), "SOLD TO")
    _text(page, (315, 188), "EXPORTER")
    _text(page, (38, 207), "Cedar Ridge Retail")
    _text(page, (38, 224), "70 Pine Avenue, Newark, NJ 07102, USA")
    _text(page, (38, 241), "Ship to: 70 Pine Avenue, Newark, NJ 07102, USA", size=8)
    _text(page, (315, 207), "Delta Harbor Exporters")
    _text(page, (315, 224), "100 Lantern Quay, Port Vale")
    _text(page, (38, 259), "Payment: Wire transfer before dispatch")
    _text(page, (38, 302), "STOCK CODE", size=8, font="hebo")
    _text(page, (150, 302), "GOODS DESCRIPTION", size=8, font="hebo")
    _text(page, (370, 302), "QTY", size=8, font="hebo")
    _text(page, (420, 302), "UNIT USD", size=8, font="hebo")
    _text(page, (500, 302), "LINE USD", size=8, font="hebo")
    _text(page, (38, 333), "TOTE-25")
    _text(page, (150, 333), "Handwoven cotton market tote bags, natural", size=8)
    _text(page, (370, 333), "250 pcs", size=8)
    _text(page, (420, 333), "3.20", size=8)
    _text(page, (500, 333), "800.00", size=8)
    _text(page, (38, 367), "MUG-12")
    _text(page, (150, 367), "Ceramic mugs, ocean glaze, 12 oz", size=8)
    _text(page, (370, 367), "100 pcs", size=8)
    _text(page, (420, 367), "4.50", size=8)
    _text(page, (500, 367), "450.00", size=8)
    _text(page, (385, 445), "Merchandise total")
    _text(page, (500, 445), "1,250.00")
    _text(page, (385, 471), "Freight")
    _text(page, (500, 471), "85.00")
    _text(page, (385, 507), "TOTAL USD")
    _text(page, (500, 507), "1,335.00", font="hebo")
    _finish(page, "po_05_export_usd.pdf")


def main() -> None:
    _standard_purchase_order()
    _alternate_layout()
    _missing_information()
    _incorrect_total()
    _export_order()
    print("Generated five fictional purchase order PDFs.")


if __name__ == "__main__":
    main()
