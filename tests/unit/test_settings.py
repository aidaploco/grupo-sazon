import pytest
from pydantic import ValidationError

from sazon_screening.settings import Settings


def test_missing_database_url_stops_startup(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_database_url_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@localhost:5434/db")
    assert Settings(_env_file=None).database_url == "postgresql://u:p@localhost:5434/db"  # type: ignore[call-arg]


def test_a_settings_error_never_echoes_the_values_it_read(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret-value-123456")
    with pytest.raises(ValidationError) as caught:
        Settings(_env_file=None)  # type: ignore[call-arg]
    assert "secret-value" not in str(caught.value)
