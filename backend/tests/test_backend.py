import logging

import pytest
from fastapi.testclient import TestClient

from yashna.app import create_app
from yashna.config import Settings


def test_health_and_logging(caplog):
    with (
        caplog.at_level(logging.INFO, logger="yashna"),
        TestClient(create_app(), base_url="http://127.0.0.1") as client,
    ):
        result = client.get("/health?marker=private-value")
        assert result.status_code == 200
        assert result.json() == {"status": "ok"}
        assert client.post("/health").status_code == 405
        assert client.get("/docs").status_code == 404
    messages = [rec.getMessage() for rec in caplog.records if rec.name == "yashna"]
    assert messages == ["Backend started", "Backend stopped"]


def test_foreign_host_rejected():
    with TestClient(create_app(), base_url="http://foreign.example") as client:
        assert client.get("/health").status_code == 400


def test_settings(monkeypatch):
    for name in ("YASHNA_PORT", "YASHNA_LOG_LEVEL"):
        monkeypatch.delenv(name, raising=False)
    assert Settings.from_env() == Settings(8765, "INFO")
    monkeypatch.setenv("YASHNA_PORT", "65535")
    monkeypatch.setenv("YASHNA_LOG_LEVEL", "warning")
    assert Settings.from_env() == Settings(65535, "WARNING")


@pytest.mark.parametrize("value", ["0", "65536", "invalid", "", "²"])
def test_invalid_port(monkeypatch, value):
    monkeypatch.setenv("YASHNA_PORT", value)
    with pytest.raises(ValueError, match="YASHNA_PORT"):
        Settings.from_env()


def test_invalid_level(monkeypatch):
    monkeypatch.setenv("YASHNA_LOG_LEVEL", "verbose")
    with pytest.raises(ValueError, match="YASHNA_LOG_LEVEL"):
        Settings.from_env()
