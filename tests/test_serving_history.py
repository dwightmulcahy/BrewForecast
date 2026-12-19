from datetime import date
import json
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection, initialize, SCHEMA_VERSION
from brewforecast.forecast import daily_sales
from brewforecast.wholesale import PATH

AUTH = ("admin", "test")
HEADERS = {"X-BrewForecast-Request": "1"}


def test_effective_dated_receipts_and_wholesale(tmp_path, monkeypatch):
    path = tmp_path / "db"
    initialize(path)
    with connection(path) as db:
        # Construct a populated v16 database and verify the upgrade doesn't infer sizes.
        db.execute("DROP TABLE variant_serving_history")
        db.execute("PRAGMA user_version=16")
        db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days,can_inventory_mode) VALUES (1,'IPA',19558,0,21,7,'on_demand')")
        db.executemany("INSERT INTO product_mappings VALUES (?,?,?,?)",
                       [("can",1,473,"can"), ("ignored",None,0,"ignored")])
        db.execute("""INSERT INTO stock_events(event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at)
            VALUES ('opening',1,'draft','2026-06-01T00:00:00+00:00','count',10000,'test','2026-06-01T00:00:00+00:00')""")
        for key, at in (("before","2026-08-01T05:59:59Z"), ("at","2026-08-01T06:00:00Z")):
            receipt = {"receipt_type":"SALE","receipt_date":at,"line_items":[{"variant_id":"can","quantity":2}]}
            db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)", (key, at, json.dumps(receipt)))
    initialize(path)
    with connection(path) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        assert db.execute("SELECT serving_ml FROM product_mappings WHERE variant_id='can'").fetchone()[0] == 473
        assert db.execute("SELECT count(*) FROM variant_serving_history").fetchone()[0] == 0
    token = "test-serving-history-" * 3
    monkeypatch.setenv("BREWFORECAST_WHOLESALE_TOKEN", token)
    with TestClient(create_app(path, credentials=AUTH)) as client:
        url = "/api/pos/mappings/can/serving-history"
        payload = {"effective_date":"2026-08-01","serving_ml":355,"reason":"Confirmed packaging change",
                   "confirm_historical_recalculation":True}
        def post(route=url, **changes):
            return client.post(route, auth=AUTH, headers=HEADERS, json={**payload, **changes})
        assert client.get(url).status_code == 401
        assert client.post(url, auth=AUTH, json=payload).status_code == 403
        assert client.get(url, auth=AUTH).json() == []
        assert post("/api/pos/mappings/unknown/serving-history").status_code == 422
        assert post("/api/pos/mappings/ignored/serving-history").status_code == 422
        assert post(confirm_historical_recalculation=False).status_code == 422
        assert post(serving_ml=0).status_code == 422
        before = client.get("/api/inventory",auth=AUTH).json()["stocks"][0]
        assert before["volume_ml"] == 10000 - 4*473
        added = post()
        assert added.status_code == 201
        assert post().json() == added.json()
        assert post(serving_ml=340).status_code == 409
        assert post(reason="Another proposed reason").status_code == 409
        # A future date is explicit and cannot change past physical receipts.
        assert post(effective_date="2099-01-01", serving_ml=500).status_code == 201
        assert len(client.get(url, auth=AUTH).json()) == 2
        after = client.get("/api/inventory",auth=AUTH).json()["stocks"][0]
        assert after["volume_ml"] == 10000 - 2*473 - 2*355
        with connection(path) as db:
            sales, first = daily_sales(db, ZoneInfo("America/Costa_Rica"), date(2026,9,1))
            assert first == date(2026,7,31)
            assert sales[(1,"can")] == {date(2026,7,31):946,date(2026,8,1):710}
            assert db.execute("SELECT count(*) FROM pos_records").fetchone()[0] == 2
        snapshot = client.post(PATH, headers={**HEADERS,"Authorization":"Bearer "+token},json={"events":[
            {"event_id":"order","variant_id":"can","quantity":2,"package":"can","state":"committed"}]})
        assert snapshot.status_code == 200
        assert snapshot.json()["demand"][0]["committed_ml"] == 710
        old = {"beer_id":1,"serving_ml":473,"channel":"can"}
        corrected = client.post("/api/pos/mappings/can/correct", auth=AUTH, headers=HEADERS,
                                json={"expected":old,"replacement":{**old,"serving_ml":355},
                                      "reason":"Historical correct","confirm_historical_recalculation":True})
        assert corrected.status_code == 409
    initialize(path)
    with connection(path) as db:
        assert db.execute("SELECT count(*) FROM variant_serving_history").fetchone()[0] == 2
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
