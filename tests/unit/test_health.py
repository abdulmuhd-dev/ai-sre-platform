import json
import logging

from app.core.logging import JsonFormatter


def test_liveness_returns_ok(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_readiness_returns_ready(client):
    response = client.get("/readyz")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ready"}


def test_json_formatter_outputs_valid_json():
    record = logging.LogRecord("test", logging.INFO, "", 0, "hello", None, None)
    parsed = json.loads(JsonFormatter().format(record))
    assert parsed["message"] == "hello"
    assert parsed["level"] == "INFO"


def test_json_formatter_includes_exception():
    try:
        raise ValueError("boom")
    except ValueError:
        import sys
        record = logging.LogRecord("test", logging.ERROR, "", 0, "failed", None, sys.exc_info())
    parsed = json.loads(JsonFormatter().format(record))
    assert "ValueError: boom" in parsed["exception"]
