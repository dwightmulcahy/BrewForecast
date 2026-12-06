import io
import json
import logging
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.logging_config import configure_logging, event, LOG
from brewforecast import sync_cli, notifications


def records(stream):
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_configuration_and_privacy():
    stream = io.StringIO()
    configure_logging({"BREWFORECAST_LOG_LEVEL":"debug"}, stream)
    try:
        event("http_request", logging.DEBUG, route="/api/beers/{id}", status=200,
              authorization="secret", body="secret", password="secret", duration_ms=1)
        LOG.error("secret password")
        rows = records(stream)
        assert rows[0]["route"] == "/api/beers/{id}"
        assert rows[0]["level"] == "DEBUG"
        assert rows[1]["event"] == "internal_log"
        assert "secret" not in stream.getvalue()
        configure_logging({"LOG_LEVEL":"WARNING"}, stream)
        event("app_start")
        event("app_stop", logging.WARNING)
        assert len(records(stream)) == 3
        with pytest.raises(ValueError):
            configure_logging({"LOG_LEVEL":"invalid"}, stream)
        with pytest.raises(ValueError):
            event("unknown")
        assert logging.getLogger("httpx").disabled
    finally:
        configure_logging({})


def test_requests(tmp_path):
    stream = io.StringIO()
    with patch("brewforecast.api.configure_logging", lambda **kwargs: configure_logging({"LOG_LEVEL":"DEBUG"},stream)):
        with TestClient(create_app(tmp_path/"db", credentials=("admin","secret"))) as client:
            assert client.get("/health?password=secret").status_code == 200
            assert client.get("/api/beers?token=secret").status_code == 401
            assert client.get("/api/private-secret",auth=("admin","secret")).status_code == 404
            assert client.put("/api/beers/12345?token=secret",auth=("admin","secret"),
                              headers={"X-BrewForecast-Request":"1"},json={}).status_code == 422
    rows = records(stream)
    assert rows[0]["event"] == "app_start"
    assert rows[-1]["event"] == "app_stop"
    requests = [row for row in rows if row["event"]=="http_request"]
    assert [row["status"] for row in requests] == [200,401,404,422]
    assert all(row["duration_ms"] >= 0 for row in requests)
    assert "secret" not in stream.getvalue()
    assert "12345" not in stream.getvalue()
    configure_logging({})


def test_failure_logging(monkeypatch):
    stream = io.StringIO()
    configure_logging({},stream)
    monkeypatch.setenv("LOYVERSE_API_TOKEN","secret")
    monkeypatch.setenv("BREWFORECAST_EMAIL_ENABLED","1")
    try:
        with patch("brewforecast.sync_cli.LoyverseClient"), patch("brewforecast.sync_cli.initialize"), patch("brewforecast.sync_cli.synchronize",side_effect=RuntimeError("secret")):
            with pytest.raises(RuntimeError):
                sync_cli.main()
        with patch("brewforecast.notifications.deliver",side_effect=RuntimeError("secret")):
            with pytest.raises(RuntimeError):
                notifications.main()
        with patch("brewforecast.notifications.deliver",return_value=True):
            notifications.main()
        with patch("brewforecast.notifications.deliver",return_value=False):
            notifications.main()
        rows = records(stream)
        assert [r["outcome"] for r in rows] == ["failed","failed","sent","suppressed"]
        assert "secret" not in stream.getvalue()
    finally:
        configure_logging({})


def test_private_rotation_and_stdout(tmp_path):
    stream = io.StringIO()
    config = {"BREWFORECAST_LOG_MAX_BYTES":"1024", "BREWFORECAST_LOG_BACKUPS":"2"}
    try:
        configure_logging(config, stream, source="app", database=tmp_path/"db")
        for i in range(100):
            event("http_request", status=200, route="/api/health", authorization="secret")
        directory = tmp_path/"logs"
        assert {p.name for p in directory.iterdir()} == {"app.jsonl", "app.jsonl.1", "app.jsonl.2"}
        assert directory.stat().st_mode & 0o777 == 0o700
        for p in directory.iterdir():
            assert p.stat().st_mode & 0o777 == 0o600
            assert p.stat().st_size <= 1024
            assert "secret" not in p.read_text()
            assert all(json.loads(line)["event"] == "http_request" for line in p.read_text().splitlines())
        assert len(records(stream)) == 100
        configure_logging(config, stream, source="worker", database=tmp_path/"db")
        event("worker_start")
        assert json.loads((directory/"worker.jsonl").read_text())["event"] == "worker_start"
    finally:
        configure_logging({})


def test_log_storage_failure_is_safe(tmp_path):
    stream = io.StringIO()
    directory = tmp_path/"logs"
    directory.mkdir()
    target = tmp_path/"private"
    target.write_text("secret")
    (directory/"app.jsonl").symlink_to(target)
    try:
        configure_logging({}, stream, source="app", database=tmp_path/"db")
        event("app_start")
        assert [r["event"] for r in records(stream)] == ["log_storage_unavailable","app_start"]
        assert target.read_text() == "secret"
        configure_logging({"BREWFORECAST_LOG_BACKUPS":"0"}, stream, source="worker", database=tmp_path/"db")
        assert records(stream)[-1]["event"] == "log_storage_unavailable"
        with pytest.raises(ValueError):
            configure_logging({}, stream, source="other", database=tmp_path/"db")
    finally:
        configure_logging({})


def test_rotating_handler_emit_failure(tmp_path):
    from brewforecast.logging_config import PrivateRotatingHandler
    stream = io.StringIO()
    try:
        configure_logging({},stream,source="app",database=tmp_path/"db")
        with patch.object(PrivateRotatingHandler,"shouldRollover",side_effect=OSError("secret")):
            event("app_start")
            event("app_stop")
        assert [r["event"] for r in records(stream)] == ["app_start","log_storage_unavailable","app_stop"]
        assert "secret" not in stream.getvalue()
    finally:
        configure_logging({})
