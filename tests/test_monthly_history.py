from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection, initialize, SCHEMA_VERSION

AUTH = ("admin", "test-password")
HEADERS = {"X-BrewForecast-Request": "1"}


def sale(month="2025-01-01", **changes):
    return {**dict(month=month,taproom_pints=100,distribution_kegs=2,
                   distribution_cans=24,pint_ml=473,keg_ml=19558,can_ml=473),**changes}


def test_import_and_volume(tmp_path):
    database = tmp_path / "db"
    with TestClient(create_app(database, credentials=AUTH)) as client:
        endpoint = "/api/history/monthly"
        assert client.get(endpoint).status_code == 401
        assert client.post(endpoint+"/import",auth=AUTH,json={"rows":[sale()]}).status_code == 403
        assert client.get(endpoint,auth=AUTH).json() == []
        rows = [sale(),sale("2025-02-01",can_ml=355)]
        response = client.post(endpoint+"/import",auth=AUTH,headers=HEADERS,json={"rows":rows})
        assert response.status_code == 200
        assert response.json() == {"inserted":2,"unchanged":0}
        assert client.post(endpoint+"/import",auth=AUTH,headers=HEADERS,json={"rows":rows}).json() == {"inserted":0,"unchanged":2}
        history = client.get(endpoint,auth=AUTH).json()
        assert history[0]["taproom_ml"] == 47300
        assert history[0]["distribution_keg_ml"] == 39116
        assert history[0]["distribution_can_ml"] == 11352
        assert history[0]["total_ml"] == 97768
        assert history[1]["distribution_can_ml"] == 8520
        response = client.post(endpoint+"/import",auth=AUTH,headers=HEADERS,
                               json={"rows":[sale("2025-03-01"),sale(taproom_pints=101)]})
        assert response.status_code == 409
        assert len(client.get(endpoint,auth=AUTH).json()) == 2
        with connection(database) as db:
            assert db.execute("SELECT COUNT(*) FROM pos_records").fetchone()[0] == 0
            assert db.execute("SELECT COUNT(*) FROM stock_events").fetchone()[0] == 0
            assert db.execute("SELECT COUNT(*) FROM sync_state").fetchone()[0] == 0


def test_invalid_rows(tmp_path):
    with TestClient(create_app(tmp_path/"db",credentials=AUTH)) as client:
        for rows in ([],[sale(),sale()],[sale("2025-01-02")],[sale("9999-01-01")],
                     [sale(taproom_pints=-1)],[sale(can_ml=0)],[sale(distribution_kegs=True)],
                     [sale(revenue=1000)],[sale(pint_ml="473")]):
            assert client.post("/api/history/monthly/import",auth=AUTH,headers=HEADERS,
                               json={"rows":rows}).status_code == 422
        assert client.get("/api/history/monthly",auth=AUTH).json() == []


def test_schema_upgrade(tmp_path):
    database = tmp_path / "db"
    initialize(database)
    with connection(database) as db:
        # Emulate an actual schema-v7 database, not just an older version marker.
        db.execute("DROP TABLE manual_sync")
        db.execute("DROP TABLE pos_month_verification")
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
        db.execute("DROP TABLE packaging_settings")
        db.execute("DROP TABLE monthly_sales")
        db.execute("PRAGMA user_version = 7")
        db.execute("INSERT INTO beers(name,keg_ml,loss_bps,lead_days,safety_days) VALUES ('Test',19558,400,21,7)")
    initialize(database)
    initialize(database)
    with connection(database) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert db.execute("SELECT name FROM beers").fetchone()[0] == "Test"
        assert db.execute("SELECT COUNT(*) FROM monthly_sales").fetchone()[0] == 0
