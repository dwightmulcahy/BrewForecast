from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection, initialize
from brewforecast.forecast import read_forecast_settings


def test_settings_migrate_and_persist(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    with connection(path) as db:
        # Rebuild a genuinely pre-v11 beers table before replaying migrations.
        for column in ("draft_enabled", "can_enabled", "can_inventory_mode", "can_ml", "can_loss_bps"):
            db.execute(f"ALTER TABLE beers DROP COLUMN {column}")
        db.execute("ALTER TABLE beers DROP COLUMN purchase_lead_days")
        db.execute("ALTER TABLE beers DROP COLUMN supplier")
        db.execute("ALTER TABLE beers DROP COLUMN supply_type")
        db.execute("ALTER TABLE stock_events DROP COLUMN original_unit")
        db.execute("ALTER TABLE stock_events DROP COLUMN original_quantity")
        db.execute("DROP TABLE stock_event_audit")
        db.execute("ALTER TABLE stock_events DROP COLUMN deleted_at")
        db.execute("ALTER TABLE stock_events DROP COLUMN revision")
        db.execute("DROP TABLE forecast_settings")
        db.execute("PRAGMA user_version=9")
    initialize(path)
    with connection(path) as db:
        assert read_forecast_settings(db) == {"include_keg_distribution": True}
        db.execute("UPDATE forecast_settings SET include_keg_distribution=0")
    initialize(path)
    with connection(path) as db:
        assert read_forecast_settings(db) == {"include_keg_distribution": False}


def test_settings_api(tmp_path):
    path = tmp_path / "db"
    auth = ("admin", "secret")
    headers = {"X-BrewForecast-Request": "1"}
    url = "/api/forecast/settings"
    with TestClient(create_app(path, credentials=auth)) as client:
        assert client.get(url).status_code == 401
        assert client.get(url, auth=auth).json() == {"include_keg_distribution": True}
        assert client.put(url, auth=auth, json={"include_keg_distribution": False}).status_code == 403
        assert client.put(url, headers=headers, json={"include_keg_distribution": False}).status_code == 401
        for invalid in ({}, {"include_keg_distribution": "false"}, {"include_keg_distribution": False, "extra": True}):
            assert client.put(url, auth=auth, headers=headers, json=invalid).status_code == 422
        assert client.put(url, auth=auth, headers=headers, json={"include_keg_distribution": False}).json() == {"include_keg_distribution": False}
    with TestClient(create_app(path, credentials=auth)) as client:
        assert client.get(url, auth=auth).json() == {"include_keg_distribution": False}
        assert client.put(url, auth=auth, headers=headers, json={"include_keg_distribution": True}).status_code == 200
