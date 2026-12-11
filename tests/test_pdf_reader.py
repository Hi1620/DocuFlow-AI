import pymupdf
import pytest

from modules.pdf_reader import (
    create_pdf_preview,
    read_pdf_document,
    render_pdf_page,
)


def make_pdf() -> bytes:
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Purchase Order PO-1001")
    content = document.tobytes()
    document.close()
    return content


def make_mult_page_pdf() -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "First page")
    document.new_page().insert_text((72, 72), "Second page purchase order total 120.00")
    content = document.tobytes()
    document.close()
    return content


def test_preview_renders_first_page_and_extracts_local_text() -> None:
    preview = create_pdf_preview(make_pdf())

    assert preview.page_count == 1
    assert "Purchase Order PO-1001" in preview.first_page_text
    assert preview.first_page_png.startswith(b"\x89PNG")
    assert preview.file_size_bytes > 0
    assert "Purchase Order PO-1001" in preview.text
    assert not preview.is_scanned


def test_preview_extracts_text_from_every_page() -> None:
    preview = create_pdf_preview(make_mult_page_pdf())

    assert preview.page_count == 2
    assert "First page" in preview.text
    assert "Second page purchase order total 120.00" in preview.text


def test_reading_pdf_metadata_does_not_render_preview(monkeypatch) -> None:
    def fail_if_rendered(*args, **kwargs):
        raise AssertionError("PDF reading must not rasterize pages.")

    monkeypatch.setattr("modules.pdf_reader.render_pdf_page", fail_if_rendered)

    info = read_pdf_document(make_mult_page_pdf())

    assert info.page_count == 2
    assert "Second page purchase order total 120.00" in info.text
    assert info.file_size_bytes > 0


def test_selected_page_can_be_rendered_for_review() -> None:
    rendered = render_pdf_page(make_mult_page_pdf(), 2)

    assert rendered.startswith(b"\x89PNG")


def test_render_rejects_page_numbers_outside_the_document() -> None:
    with pytest.raises(ValueError, match="within this PDF"):
        render_pdf_page(make_mult_page_pdf(), 3)


@pytest.mark.parametrize("content", [b"", b"not a pdf"])
def test_preview_rejects_empty_or_invalid_pdf(content: bytes) -> None:
    with pytest.raises(ValueError):
        create_pdf_preview(content)


def test_preview_rejects_corrupted_pdf() -> None:
    with pytest.raises(ValueError, match="valid, unprotected PDF"):
        create_pdf_preview(b"%PDF-1.7\ncorrupted document")


def test_preview_rejects_password_protected_pdf() -> None:
    document = pymupdf.open()
    document.new_page()
    content = document.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner",
        user_pw="fictional-password",
    )
    document.close()

    with pytest.raises(ValueError, match="password-protected"):
        create_pdf_preview(content)


def test_preview_detects_image_only_pdf() -> None:
    document = pymupdf.open()
    page = document.new_page()
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 24, 24))
    pixmap.clear_with(240)
    page.insert_image(pymupdf.Rect(72, 72, 240, 240), stream=pixmap.tobytes("png"))
    content = document.tobytes()
    document.close()

    preview = create_pdf_preview(content)

    assert preview.text == ""
    assert preview.is_scanned
