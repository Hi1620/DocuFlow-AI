from pathlib import Path

from streamlit.testing.v1 import AppTest


def test_all_navigation_sections_render_without_streamlit_errors(monkeypatch) -> None:
    monkeypatch.setenv("DOCUFLOW_ENV", "development")
    monkeypatch.setenv("DOCUFLOW_ALLOW_UNAUTHENTICATED_STREAMLIT", "1")
    monkeypatch.setenv("STREAMLIT_SERVER_ADDRESS", "127.0.0.1")
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(app_path, default_timeout=20).run()
    assert not app.exception

    for page_name in (
        "Overview",
        "Upload Document",
        "Document History",
        "Business Reports",
        "Help & Support",
    ):
        next(button for button in app.button if button.label == page_name).click().run()
        assert not app.exception, page_name

    next(button for button in app.button if button.label == "Business Reports").click().run()
    tab_labels = {tab.label for tab in app.tabs}
    assert {"Operations", "Benchmark Lab", "Business Impact"} <= tab_labels
