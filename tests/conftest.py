import pytest


@pytest.fixture(autouse=True)
def isolate_docuflow_database(tmp_path, monkeypatch):
    """Keep test and AppTest records out of the user's persistent database."""
    monkeypatch.setenv("DOCUFLOW_DATA_DIR", str(tmp_path / "docuflow-data"))
    monkeypatch.setenv("DOCUFLOW_ENV", "development")
    monkeypatch.setenv("DOCUFLOW_ALLOW_UNAUTHENTICATED_STREAMLIT", "1")
    monkeypatch.setenv("STREAMLIT_SERVER_ADDRESS", "127.0.0.1")
