import sqlite3

import pytest
from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection, initialize, ready


def test_health_and_idempotent_migration(tmp_path):
    path = tmp_path / "nested" / "brew.db"
    with TestClient(create_app(path)) as client:
        assert client.get("/health").json() == {"status": "ok"}
    initialize(path)
    assert ready(path)
    with connection(path) as db:
        assert db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        db.execute("INSERT INTO beers(name,keg_ml,loss_bps,lead_days,safety_days) VALUES ('IPA',19558,400,21,7)")
    with connection(path) as db:
        assert db.execute("SELECT name FROM beers").fetchone()[0] == "IPA"


def test_constraints_and_rollback(tmp_path):
    path = tmp_path / "brew.db"
    initialize(path)
    with pytest.raises(sqlite3.IntegrityError):
        with connection(path) as db:
            db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days) VALUES (1,'IPA',19558,400,21,7)")
            db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days) VALUES (2,'Bad',0,400,21,7)")
    with connection(path) as db:
        assert db.execute("SELECT count(*) FROM beers").fetchone()[0] == 0


def test_reject_newer_schema(tmp_path):
    path = tmp_path / "brew.db"
    with connection(path) as db:
        db.execute("PRAGMA user_version = 99")
    with pytest.raises(RuntimeError, match="newer"):
        initialize(path)


def test_health_reports_schema_mismatch(tmp_path):
    path = tmp_path / "brew.db"
    with TestClient(create_app(path)) as client:
        with connection(path) as db:
            db.execute("PRAGMA user_version = 0")
        assert client.get("/health").status_code == 503


def test_health_reports_unavailable_database(tmp_path, monkeypatch):
    with TestClient(create_app(tmp_path / "brew.db")) as client:
        def unavailable(_path):
            raise sqlite3.OperationalError("private path")
        monkeypatch.setattr("brewforecast.api.ready", unavailable)
        response = client.get("/health")
        assert response.status_code == 503
        assert "private path" not in response.text
