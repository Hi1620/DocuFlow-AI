import os

import pytest

from backend.config import load_local_environment, local_environment_path


_AI_ENVIRONMENT_VARIABLES = (
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
    "GEMINI_BACKUP_ENABLED",
    "LOCAL_AI_TIMEOUT_SECONDS",
)


def test_local_environment_loads_ai_settings_without_printing_values(
    tmp_path,
    monkeypatch,
    capsys,
) -> None:
    for name in _AI_ENVIRONMENT_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "GEMINI_API_KEY=fictional-test-key\n"
        "GEMINI_MODEL=gemini-3.5-flash-lite\n"
        "GEMINI_BACKUP_ENABLED=true\n"
        "LOCAL_AI_TIMEOUT_SECONDS=30\n",
        encoding="utf-8",
    )

    load_local_environment(env_file)

    assert os.environ["GEMINI_API_KEY"] == "fictional-test-key"
    assert os.environ["GEMINI_MODEL"] == "gemini-3.5-flash-lite"
    assert os.environ["GEMINI_BACKUP_ENABLED"] == "true"
    assert os.environ["LOCAL_AI_TIMEOUT_SECONDS"] == "30"
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_process_environment_takes_precedence_over_local_file(
    tmp_path,
    monkeypatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "fictional-process-value")
    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_API_KEY=fictional-file-value\n", encoding="utf-8")

    load_local_environment(env_file)

    assert os.environ["GEMINI_API_KEY"] == "fictional-process-value"


def test_default_environment_file_is_outside_the_repository(
    tmp_path,
    monkeypatch,
) -> None:
    local_app_data = tmp_path / "Local"
    monkeypatch.setenv("LOCALAPPDATA", str(local_app_data))
    expected_path = local_app_data / "DocuFlowAI" / ".env"
    expected_path.parent.mkdir(parents=True)
    expected_path.write_text(
        "GEMINI_MODEL=gemini-3.5-flash-lite\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("GEMINI_MODEL", raising=False)

    load_local_environment()

    assert local_environment_path() == expected_path
    assert os.environ["GEMINI_MODEL"] == "gemini-3.5-flash-lite"


def test_local_environment_reports_malformed_lines_without_echoing_content(
    tmp_path,
    monkeypatch,
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "GEMINI_API_KEY=fictional-test-key\nthis is not an assignment\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="line 2") as error:
        load_local_environment(env_file)

    assert "fictional-test-key" not in str(error.value)
