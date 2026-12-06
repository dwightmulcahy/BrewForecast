import json
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection

HEADERS = {"X-BrewForecast-Request": "1"}


def test_shared_sales_deplete_one_physical_pool(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        def create(**payload):
            return client.post("/api/beers", json=payload, headers=HEADERS).json()["id"]
        shared = create(name="Shared", can_inventory_mode="on_demand",
                        loss_bps=0, can_loss_bps=500)
        purchased = create(name="Purchased", supply_type="purchased", draft_enabled=False)
        now = datetime.now(timezone.utc)
        start = (now - timedelta(days=20)).isoformat()
        sale_time = (now - timedelta(days=1)).isoformat()
        with connection(path) as db:
            db.executemany("INSERT INTO product_mappings VALUES (?,?,?,?)",
                           [("draft",shared,473,"draft"), ("can",shared,355,"can"),
                            ("keg",shared,19558,"distribution"), ("purchased",purchased,473,"can")])
            for beer, stock, volume in [(shared,"draft",50000),(purchased,"can",5000)]:
                db.execute("""INSERT INTO stock_events
                    (event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at)
                    VALUES (?,?,?,?,'count',?,'Synthetic count',?)""",
                    (stock,beer,stock,start,volume,start))
            lines = [{"variant_id": key, "quantity": quantity} for key, quantity in
                     [("draft",2),("can",2),("keg",1),("purchased",1)]]
            for key, kind, date in [("sale","SALE",sale_time),("refund","REFUND",sale_time),
                                     ("old","SALE",(now-timedelta(days=21)).isoformat())]:
                db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)",
                           (key,date,json.dumps({"receipt_type":kind,"receipt_date":date,"line_items":lines})))
        snapshot = client.get("/api/inventory").json()
        stocks = {(r["beer_id"],r["stock_type"]):r for r in snapshot["stocks"]}
        assert stocks[(shared,"draft")]["volume_ml"] == 50000-946-747-19558
        assert not stocks[(shared,"can")]["physical_pool"]
        assert stocks[(purchased,"can")]["volume_ml"] == 4527
        assert not stocks[(purchased,"draft")]["physical_pool"]
        assert client.get("/api/inventory").json() == snapshot
        forecasts = client.get("/api/forecasts").json()["forecasts"]
        assert {(r["beer_id"],r["stock_type"]) for r in forecasts} == {(shared,"draft"),(purchased,"can")}
        row = next(r for r in forecasts if r["beer_id"] == shared)
        assert set(row["channel_forecasts"]) == {"draft","distribution","can"}
        assert row["shared_keg_inventory"]
        assert client.post("/api/inventory/events",headers=HEADERS,json={
            "event_key":"invalid","beer_id":shared,"stock_type":"can","occurred_at":sale_time,
            "kind":"count","volume_ml":10,"note":"Synthetic count"}).status_code == 422


def test_mapping_validation_for_disabled_formats(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        beer = client.post("/api/beers", headers=HEADERS, json={
            "name":"Purchased cans", "supply_type":"purchased", "draft_enabled":False}).json()
        with connection(path) as db:
            db.execute("INSERT INTO pos_records VALUES ('items','item','now',?)",
                       (json.dumps({"variants":[{"id":"v"}]}),))
        mapping = {"beer_id":beer["id"],"channel":"draft","serving_ml":473}
        assert client.put("/api/pos/mappings/v", headers=HEADERS,json=mapping).status_code == 422
        mapping["channel"]="can"
        assert client.put("/api/pos/mappings/v", headers=HEADERS,json=mapping).status_code == 200
        correction={"expected":mapping,"replacement":{**mapping,"channel":"distribution"},
                    "reason":"Synthetic correction","confirm_historical_recalculation":True}
        assert client.post("/api/pos/mappings/v/correct",headers=HEADERS,json=correction).status_code == 422


def test_shared_loss_change_requires_new_physical_baseline(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        beer = client.post("/api/beers", headers=HEADERS, json={
            "name":"Synthetic shared", "can_inventory_mode":"on_demand"}).json()
        identity = beer["id"]
        url = f"/api/beers/{identity}"
        old = (datetime.now(timezone.utc)-timedelta(days=30)).isoformat()
        with connection(path) as db:
            db.execute("""INSERT INTO stock_events
                (event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at)
                VALUES ('old-count',?,'draft',?,'count',20000,'Synthetic count',?)""",
                (identity,old,old))
            db.execute("INSERT INTO product_mappings VALUES ('v',?,355,'can')", (identity,))
            for i in range(1,25):
                at = (datetime.now(timezone.utc)-timedelta(days=i)).isoformat()
                db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)",
                    (str(i),at,json.dumps({"receipt_type":"SALE","receipt_date":at,
                        "line_items":[{"variant_id":"v","quantity":1}]})))
        before = client.get("/api/forecasts").json()["forecasts"][0]
        assert before["forecast"] is not None
        replacement = {"name":"Synthetic shared","can_inventory_mode":"on_demand","can_loss_bps":500}
        assert client.put(url,headers=HEADERS,json=replacement).status_code == 409
        preview = client.get(url+"/reconciliation").json()
        assert client.post(url+"/reconciliation",headers=HEADERS,json={
            "replacement":replacement,"expected":preview["expected"],"draft_ml":12000,
            "can_ml":0,"reason":"Synthetic physical recount","confirm_physical_counts":True}).status_code == 200
        snapshot = client.get("/api/inventory").json()
        keg = next(r for r in snapshot["stocks"] if r["stock_type"]=="draft")
        assert keg["volume_ml"] == 12000
        after = client.get("/api/forecasts").json()["forecasts"][0]
        assert after["history_start_after_reconciliation"] is not None
        assert after["forecast"] is None
        assert after["status"] == "insufficient_history"
        with connection(path) as db:
            assert db.execute("SELECT COUNT(*) FROM pos_records WHERE resource='receipts'").fetchone()[0] == 24
