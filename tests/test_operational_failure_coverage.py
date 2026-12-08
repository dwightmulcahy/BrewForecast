"""Exercise operational failure handling and actual command entry points."""
import io
import json
import os
import runpy
import sqlite3
import sys
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.backup import verify
from brewforecast.db import initialize
from brewforecast.logging_config import configure_logging
from brewforecast.seasonal import combined_candidate


def test_startup_failure_is_logged_without_secret(tmp_path):
    stream = io.StringIO()
    try:
        with patch("brewforecast.api.configure_logging", lambda **kwargs: configure_logging({}, stream)):
            with patch("brewforecast.api.initialize", side_effect=RuntimeError("private database path")):
                with pytest.raises(RuntimeError, match="private database path"):
                    with TestClient(create_app(tmp_path / "db")):
                        pass
        rows = [json.loads(line) for line in stream.getvalue().splitlines()]
        assert rows[-1]["event"] == "startup_failed"
        assert rows[-1]["error_type"] == "RuntimeError"
        assert "private database path" not in stream.getvalue()
    finally:
        configure_logging({})


def test_unhandled_request_failure_is_logged_safely(tmp_path):
    stream = io.StringIO()
    app = create_app(tmp_path / "db")

    @app.get("/api/test-failure")
    def fail():
        raise RuntimeError("private exception details")

    try:
        with patch("brewforecast.api.configure_logging", lambda **kwargs: configure_logging({}, stream)):
            with TestClient(app, raise_server_exceptions=False) as client:
                response = client.get("/api/test-failure")
                assert response.status_code == 500
                assert "private exception details" not in response.text
        row = next(json.loads(line) for line in stream.getvalue().splitlines()
                   if json.loads(line)["event"] == "http_request")
        assert row["status"] == 500
        assert row["error_type"] == "RuntimeError"
        assert row["route"] == "/api/test-failure"
        assert "private exception details" not in stream.getvalue()
    finally:
        configure_logging({})


def test_log_read_failure_returns_service_unavailable(tmp_path):
    auth = ("admin", "test")
    with TestClient(create_app(tmp_path / "db", credentials=auth)) as client:
        with patch("brewforecast.log_api.read_tail", side_effect=OSError("private storage path")):
            response = client.get("/api/logs/app", auth=auth)
    assert response.status_code == 503
    assert response.json() == {"detail": "Log storage unavailable"}


def test_log_directory_symlink_and_hardlinked_file_are_rejected(tmp_path):
    stream = io.StringIO()
    private = tmp_path / "private"
    private.mkdir()
    original = private / "original"
    original.write_text("unchanged")
    logs = tmp_path / "logs"
    logs.symlink_to(private, target_is_directory=True)
    try:
        configure_logging({}, stream, source="app", database=tmp_path / "db")
        assert json.loads(stream.getvalue().splitlines()[-1])["event"] == "log_storage_unavailable"
        assert not (private / "app.jsonl").exists()
        logs.unlink()
        logs.mkdir()
        os.link(original, logs / "app.jsonl")
        configure_logging({}, stream, source="app", database=tmp_path / "db")
        assert json.loads(stream.getvalue().splitlines()[-1])["event"] == "log_storage_unavailable"
        assert original.read_text() == "unchanged"
    finally:
        configure_logging({})


def test_backup_rejects_foreign_key_violation(tmp_path):
    database = tmp_path / "bad.db"
    initialize(database)
    with sqlite3.connect(database) as db:
        db.execute("CREATE TABLE test_parent (id INTEGER PRIMARY KEY)")
        db.execute("CREATE TABLE test_child (parent_id INTEGER REFERENCES test_parent(id))")
        db.execute("INSERT INTO test_child VALUES (123)")
    with pytest.raises(RuntimeError, match="foreign key check failed"):
        verify(database)


def test_backup_rejects_failed_integrity_check(tmp_path):
    # Simulate SQLite's documented integrity_check diagnostic result.
    with patch("brewforecast.backup.sqlite3.connect") as connect:
        db = connect.return_value.__enter__.return_value
        db.execute.return_value.fetchone.return_value = ("page integrity error",)
        with pytest.raises(RuntimeError, match="integrity check failed"):
            verify(tmp_path / "bad.db")
        db.execute.assert_called_once_with("PRAGMA integrity_check")


def test_backup_module_entrypoint(tmp_path, monkeypatch):
    database = tmp_path / "db"
    initialize(database)
    monkeypatch.setattr(sys, "argv", ["backup", "verify", str(database)])
    runpy.run_module("brewforecast.backup", run_name="__main__")


def test_worker_health_module_entrypoint(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("BREWFORECAST_DB", str(tmp_path / "missing"))
    with pytest.raises(SystemExit) as error:
        runpy.run_module("brewforecast.worker_health", run_name="__main__")
    assert error.value.code == 1
    assert not json.loads(capsys.readouterr().out)["healthy"]


def test_sync_module_failure_exit(tmp_path, monkeypatch):
    monkeypatch.setenv("BREWFORECAST_DB", str(tmp_path / "db"))
    monkeypatch.setenv("LOYVERSE_API_TOKEN", "")
    try:
        with pytest.raises(SystemExit) as error:
            runpy.run_module("brewforecast.sync_cli", run_name="__main__")
        assert error.value.code == 1
    finally:
        configure_logging({})


def test_combined_candidate_requires_history():
    from datetime import date
    assert combined_candidate([], [], date(2026, 12, 8)) is None
