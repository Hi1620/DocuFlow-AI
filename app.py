from pathlib import Path
import os

import streamlit as st

if (
    os.getenv("DOCUFLOW_ALLOW_UNAUTHENTICATED_STREAMLIT") != "1"
    or os.getenv("DOCUFLOW_ENV", "development").casefold() != "development"
    or st.get_option("server.address") not in {"127.0.0.1", "localhost"}
):
    st.error(
        "The unauthenticated Streamlit fallback is disabled. "
        "Use the authenticated React and FastAPI application."
    )
    st.stop()

from modules.ai_engine import check_ollama_connection
from modules.database import get_database_path, initialize_database
from views import help, history, overview, reports, upload
from views.ui import render_page_header

BASE_DIR = Path(__file__).parent
PAGES = {
    "Overview": overview.render,
    "Upload Document": upload.render,
    "Document History": history.render,
    "Business Reports": reports.render,
    "Help & Support": help.render,
}
NAVIGATION_GROUPS = {
    "WORKSPACE": (
        ("Overview", ":material/dashboard:"),
        ("Upload Document", ":material/add_box:"),
        ("Document History", ":material/folder_open:"),
        ("Business Reports", ":material/analytics:"),
    ),
    "RESOURCES": (("Help & Support", ":material/help_outline:"),),
}


def _apply_pending_navigation() -> None:
    destination = st.session_state.pop("pending_navigation", None)
    if destination in PAGES:
        st.session_state["navigation"] = destination


def _queue_navigation(destination: str) -> None:
    st.session_state["pending_navigation"] = destination


@st.cache_data(ttl=15, show_spinner=False)
def _cached_ollama_status():
    return check_ollama_connection()


def _render_sidebar() -> str:
    with st.sidebar:
        st.markdown(
            """
            <div class="brand-lockup">
                <span class="brand-mark" aria-hidden="true">
                  <svg viewBox="0 0 24 24" fill="none">
                    <path d="M7 3.75h7l4 4v12.5H7a2 2 0 0 1-2-2v-12.5a2 2 0 0 1 2-2Z"
                      stroke="currentColor" stroke-width="1.7" stroke-linejoin="round"/>
                    <path d="M14 3.75v4h4M8.5 12h7M8.5 15.5h7" stroke="currentColor"
                      stroke-width="1.7" stroke-linecap="round"/>
                  </svg>
                </span>
                <span class="brand-name">DocuFlow <b>AI</b></span>
            </div>
            <div class="brand-tagline">Document operations</div>
            """,
            unsafe_allow_html=True,
        )
        selected = st.session_state["navigation"]
        for group, pages in NAVIGATION_GROUPS.items():
            st.markdown(
                f'<div class="sidebar-section-label">{group}</div>',
                unsafe_allow_html=True,
            )
            for page, icon in pages:
                st.button(
                    page,
                    key=f"navigation_{page}",
                    icon=icon,
                    type="primary" if selected == page else "secondary",
                    use_container_width=True,
                    on_click=_queue_navigation,
                    args=(page,),
                )
        st.markdown('<div class="sidebar-bottom">', unsafe_allow_html=True)
        ollama_status = _cached_ollama_status()
        if ollama_status.connected and ollama_status.model_available:
            st.markdown(
                '<div class="connection-indicator"><span class="status-dot online"></span>'
                '<span><b>Local processing ready</b><small>Ollama · on this device</small></span></div>',
                unsafe_allow_html=True,
            )
        elif ollama_status.connected:
            st.markdown(
                '<div class="connection-indicator"><span class="status-dot warning"></span>'
                '<span><b>Local AI unavailable</b><small>Configured model not found</small></span></div>',
                unsafe_allow_html=True,
            )
        else:
            st.markdown(
                '<div class="connection-indicator"><span class="status-dot offline"></span>'
                '<span><b>Local AI offline</b><small>Deterministic parsing remains available</small></span></div>',
                unsafe_allow_html=True,
            )
        st.markdown(
            '<div class="sidebar-footnote">Local workspace · Your files stay on this device</div>'
            "</div>",
            unsafe_allow_html=True,
        )
    return selected


def main() -> None:
    st.set_page_config(
        page_title="DocuFlow AI | Intelligent Document Automation",
        page_icon=":material/description:",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    database_path = get_database_path()
    initialized_path = st.session_state.get("docuflow_initialized_database")
    if initialized_path != str(database_path):
        initialize_database(database_path)
        st.session_state["docuflow_initialized_database"] = str(database_path)
    _apply_pending_navigation()
    if "navigation" not in st.session_state:
        st.session_state["navigation"] = "Overview"
    css_path = BASE_DIR / "assets" / "style.css"
    st.markdown(
        f"<style>{css_path.read_text(encoding='utf-8')}</style>",
        unsafe_allow_html=True,
    )
    selected_page = _render_sidebar()
    render_page_header(selected_page)
    PAGES[selected_page]()


if __name__ == "__main__":
    main()
