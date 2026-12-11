from dataclasses import dataclass
import re

import pymupdf

MAX_PREVIEW_DIMENSION = 1600


@dataclass(frozen=True)
class PdfDocumentInfo:
    page_count: int
    first_page_text: str
    file_size_bytes: int
    text: str
    is_scanned: bool
    page_texts: tuple[str, ...] = ()


@dataclass(frozen=True)
class PdfPreview:
    page_count: int
    first_page_text: str
    first_page_png: bytes
    file_size_bytes: int
    text: str
    is_scanned: bool


def read_pdf_document(
    content: bytes,
    *,
    max_preview_chars: int = 1200,
) -> PdfDocumentInfo:
    """Validate a PDF and read text without rasterizing any pages."""
    if not content:
        raise ValueError("This PDF is empty.")

    try:
        with pymupdf.open(stream=content, filetype="pdf") as document:
            if document.is_encrypted or document.needs_pass:
                raise ValueError(
                    "This PDF is password-protected. Remove its password and try again."
                )
            if document.page_count == 0:
                raise ValueError("This PDF does not contain any pages.")

            page_text: list[str] = []
            has_images = False
            for page in document:
                page_text.append(page.get_text("text").strip())
                has_images = has_images or bool(page.get_images(full=True))

            full_text = "\n\n".join(text for text in page_text if text)
            return PdfDocumentInfo(
                page_count=document.page_count,
                first_page_text=page_text[0][:max_preview_chars],
                file_size_bytes=len(content),
                text=full_text,
                is_scanned=not bool(re.search(r"\w", full_text)) and has_images,
                page_texts=tuple(page_text),
            )
    except (pymupdf.FileDataError, pymupdf.EmptyFileError) as exc:
        raise ValueError(
            "We could not read this PDF. Check that the file is a valid, unprotected PDF."
        ) from exc
    except RuntimeError as exc:
        raise ValueError(
            "We could not open this PDF. Check that the file is valid and not password-protected."
        ) from exc


def create_pdf_preview(
    content: bytes,
    *,
    max_preview_chars: int = 1200,
    render_scale: float = 1.25,
) -> PdfPreview:
    """Read PDF text and explicitly render its first page for callers needing a preview."""
    info = read_pdf_document(content, max_preview_chars=max_preview_chars)
    return PdfPreview(
        page_count=info.page_count,
        first_page_text=info.first_page_text,
        first_page_png=render_pdf_page(content, 1, render_scale=render_scale),
        file_size_bytes=info.file_size_bytes,
        text=info.text,
        is_scanned=info.is_scanned,
    )


def render_pdf_page(
    content: bytes,
    page_number: int,
    *,
    render_scale: float = 1.25,
) -> bytes:
    """Render a one-based PDF page number to PNG without writing the PDF to disk."""
    if not content:
        raise ValueError("This PDF is empty.")
    try:
        with pymupdf.open(stream=content, filetype="pdf") as document:
            if document.is_encrypted or document.needs_pass:
                raise ValueError(
                    "This PDF is password-protected. Remove its password and try again."
                )
            if page_number < 1 or page_number > document.page_count:
                raise ValueError("Choose a page number within this PDF.")
            page = document.load_page(page_number - 1)
            largest_side = max(page.rect.width, page.rect.height)
            bounded_scale = min(render_scale, MAX_PREVIEW_DIMENSION / largest_side)
            return page.get_pixmap(
                matrix=pymupdf.Matrix(bounded_scale, bounded_scale),
                alpha=False,
            ).tobytes("png")
    except (pymupdf.FileDataError, pymupdf.EmptyFileError) as exc:
        raise ValueError(
            "We could not read this PDF. Check that the file is a valid, unprotected PDF."
        ) from exc
    except RuntimeError as exc:
        raise ValueError(
            "We could not open this PDF. Check that the file is valid and not password-protected."
        ) from exc
