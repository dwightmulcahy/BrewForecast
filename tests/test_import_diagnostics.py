from datetime import datetime, timezone
import json
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection, initialize
from brewforecast.import_diagnostics import receipt_history

NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)


def insert(db, identity, day, kind="SALE", **extra):
    payload = {"receipt_date": day, "receipt_type": kind, **extra}
    db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)",
               (identity, "unused", json.dumps(payload)))


def test_empty_and_stale_history(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    with connection(path) as db:
        result = receipt_history(db, now=NOW)
        assert result["completeness"] == "unverified"
        assert result["first_receipt_day"] is None
        assert result["last_receipt_day"] is None
        assert result["trailing_receipt_free_days"] is None
        assert result["days_with_receipts"] == 0
        assert not result["sync_current"]
        for watermark in ("2026-12-01T00:00:00Z", "2026-12-06T00:00:00Z", "invalid"):
            db.execute("INSERT OR REPLACE INTO sync_state VALUES ('receipts',?)", (watermark,))
            assert not receipt_history(db, now=NOW)["sync_current"]


def test_activity_gaps_not_proof_of_missing_sales(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    with connection(path) as db:
        insert(db, "1", "2026-11-01T02:00:00Z")  # October 31 in Costa Rica
        insert(db, "2", "2026-11-10T12:00:00Z", "REFUND")
        insert(db, "3", "2026-11-10T13:00:00Z", cancelled_at="2026-11-10T14:00:00Z")
        insert(db, "4", "2026-12-05T10:00:00Z")
        insert(db, "5", "2026-12-06T10:00:00Z")
        insert(db, "6", "bad")
        insert(db, "7", "2026-11-11T10:00:00Z", "UNKNOWN")
        insert(db, "8", "2026-11-12T10:00:00Z")
        db.execute("INSERT INTO sync_state VALUES ('receipts','2026-12-05T11:00:00Z')")
        result = receipt_history(db, now=NOW, tz=ZoneInfo("America/Costa_Rica"))
        assert result["receipt_counts"] == {"sale":3,"refund":1,"cancelled":1,"invalid":3}
        assert result["first_receipt_day"] == "2026-10-31"
        assert result["last_receipt_day"] == "2026-11-12"
        assert result["days_with_receipts"] == 3
        assert result["receipt_free_gaps"] == [{"start":"2026-11-01","end":"2026-11-09","days":9}]
        assert result["trailing_receipt_free_days"] == 22
        assert result["sync_current"]
        assert result["completeness"] == "unverified"


def test_authenticated_history_and_forecast(tmp_path):
    with TestClient(create_app(tmp_path / "db", credentials=("admin","test-secret"))) as client:
        assert client.get("/api/pos/history").status_code == 401
        response = client.get("/api/pos/history", auth=("admin","test-secret"))
        assert response.status_code == 200
        assert response.json()["completeness"] == "unverified"
        result = client.get("/api/forecasts", auth=("admin","test-secret")).json()
        assert result["receipt_history"]["completeness"] == "unverified"
