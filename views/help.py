from __future__ import annotations

import streamlit as st

from views.ui import render_section_header


def _help_section(title: str, content: str, *, expanded: bool = False) -> None:
    with st.expander(title, expanded=expanded):
        st.markdown(content)


def render() -> None:
    render_section_header("Help and operating guidance")
    st.caption("Short instructions for everyday purchase order processing.")

    _help_section(
        "Getting started",
        "Choose **New Document** in the sidebar, select a purchase order PDF, and run "
        "processing. Compare every suggested value with the original before approving.",
        expanded=True,
    )
    _help_section(
        "Uploading documents",
        "Text-based, multi-page PDF purchase orders up to 20 MB are supported. The PDF "
        "preview stays collapsed until opened. Scanned or image-only PDFs need OCR, which "
        "is not currently available.",
    )
    _help_section(
        "Reviewing extracted information",
        "Check order details, buyer and supplier information, line items, and financial "
        "totals. Edit any incorrect or missing values. Resolve blocking validation issues "
        "and review warnings against the source PDF.",
    )
    _help_section(
        "Approval and Excel export",
        "Approval is available only after required fields and financial checks pass, and "
        "you confirm the review. The approved revision can then be exported to Excel. "
        "Rejected and unapproved revisions cannot be exported.",
    )
    _help_section(
        "Benchmarking",
        "Benchmark Lab contains separate manual and AI-assisted records for bundled "
        "fictional documents. Pairing requires comparable tasks and explicit confirmation. "
        "Benchmark values are not operational document records or verified business savings.",
    )
    _help_section(
        "Local AI troubleshooting",
        "AI extraction uses the configured local Ollama model. If the service or model is "
        "unavailable, deterministic PDF parsing may still provide fields. A timed-out or "
        "failed request can be retried after checking local memory and Ollama; uploaded "
        "content and locally parsed fields remain available in the current session.",
    )
    _help_section(
        "Privacy and data storage",
        "PDF reading and extraction run on this device. Document files are not retained "
        "after the upload session, while extracted fields, approvals, corrections, and "
        "benchmark records are stored in the local SQLite database. This application does "
        "not encrypt that database or create automatic backups. Avoid confidential files "
        "in synchronized folders unless approved by your organization.",
    )

    render_section_header("Frequently asked questions")
    _help_section(
        "Why does a value need manual verification?",
        "Purchase order layouts vary, and extraction can miss or misread information. "
        "Use the PDF preview and validation messages as a guide; the reviewer remains "
        "responsible for confirming the final values.",
    )
    _help_section(
        "What is not currently supported?",
        "OCR for scanned PDFs, cloud processing, database encryption, and automatic backups "
        "are not available. No external paid service or CDN is required.",
    )
