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
