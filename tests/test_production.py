import json

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection

HEADERS = {"X-BrewForecast-Request": "1"}


def test_production(tmp_path):
    with TestClient(create_app(tmp_path / "db")) as client:
        client.post("/api/beers", json={"name":"IPA"}, headers=HEADERS)
        assert len(client.get("/api/production/equipment").json()) == 8
        base = "/api/production"
        batch = {"batch_key":"first","beer_id":1,"brew_date":"2026-12-05",
                 "transfer_date":"2026-12-20","ready_date":"2026-12-25",
                 "brewhouse_id":1,"fermenter_id":2,"brite_id":7,
                 "draft_ml":600000,"can_ml":100000}
        def post(**changes):
            return client.post(base+"/batches", json={**batch,**changes}, headers=HEADERS)
        assert post(ready_date="2026-12-01").status_code == 422
        assert post(draft_ml=0,can_ml=0).status_code == 422
        assert post(beer_id=99).status_code == 404
        assert post(fermenter_id=7).status_code == 422
        assert post(draft_ml=900000).status_code == 422
        assert post().status_code == 201
        assert post().status_code == 201
        assert post(can_ml=1).status_code == 409
        assert post(batch_key="second").status_code == 409
        assert len(client.get(base+"/batches").json()) == 1
        assert client.get("/api/forecasts").json()["forecasts"][0]["scheduled_receipts"][0]["volume_ml"] == 600000
        assert client.put(base+"/equipment/99",json={"capacity_ml":800000},headers=HEADERS).status_code == 404
        assert client.put(base+"/equipment/2",json={"capacity_ml":800000,"active":False},headers=HEADERS).status_code == 409
        assert client.put(base+"/equipment/3",json={"capacity_ml":800000},headers=HEADERS).status_code == 200
        assert client.put(base+"/batches/99",json=batch,headers=HEADERS).status_code == 404
        assert client.put(base+"/batches/1",json={**batch,"ready_date":"2026-12-26"},headers=HEADERS).status_code == 200
        def status(value, ident=1):
            return client.post(f"{base}/batches/{ident}/status",json={"status":value},headers=HEADERS)
        def complete(draft=500000,can=100000,ident=1):
            return client.post(f"{base}/batches/{ident}/complete",json={"draft_ml":draft,"can_ml":can},headers=HEADERS)
        assert status("conditioning",99).status_code == 404
        assert status("conditioning").status_code == 409
        assert complete(ident=99).status_code == 404
        assert complete().status_code == 409
        assert status("brewing").status_code == 200
        assert status("brewing").status_code == 200
        assert client.put(base+"/batches/1",json=batch,headers=HEADERS).status_code == 409
        assert status("fermenting").status_code == 200
        assert status("conditioning").status_code == 200
        assert complete(draft=900000).status_code == 422
        assert complete().status_code == 200
        assert complete().status_code == 200
        assert complete(draft=1).status_code == 409
        assert status("cancelled").status_code == 409
        events = client.get("/api/inventory/events").json()
        assert len(events) == 2
        assert sum(e["volume_ml"] for e in events) == 600000
        assert not client.get("/api/forecasts").json()["forecasts"][0]["scheduled_receipts"]
        assert post(batch_key="second").status_code == 201
        assert status("cancelled",2).status_code == 200


def test_count_pos_consumption_planned_supply_and_packaging_reconcile(tmp_path):
    """Exercise one isolated brewery workflow against the real API and database."""
    path = tmp_path / "workflow.db"
    with TestClient(create_app(path)) as client:
        assert client.post("/api/beers", json={"name": "Acceptance IPA"}, headers=HEADERS).status_code == 201
        for stock, volume in [("draft", 19558), ("can", 0)]:
            event = {"event_key": "opening-" + stock, "beer_id": 1,
                     "stock_type": stock, "kind": "count", "volume_ml": volume,
                     "occurred_at": "2026-01-01T00:00:00Z", "note": "Acceptance baseline"}
            assert client.post("/api/inventory/events", json=event, headers=HEADERS).status_code == 201
        # Fixture represents already ingested Loyverse records, not a live POS call.
        with connection(path) as db:
            db.execute("INSERT INTO product_mappings VALUES ('pint',1,473,'draft')")
            receipt = {"receipt_type": "SALE", "receipt_date": "2026-01-02T00:00:00Z",
                       "line_items": [{"variant_id": "pint", "quantity": 2}]}
            db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)",
                       ("acceptance-sale", "now", json.dumps(receipt)))

        def balances():
            return {s["stock_type"]: s["volume_ml"] for s in client.get("/api/inventory").json()["stocks"]}

        def draft_forecast():
            return next(f for f in client.get("/api/forecasts").json()["forecasts"]
                        if f["beer_id"] == 1 and f["stock_type"] == "draft")

        opening = {"draft": 19558 - 946, "can": 0}
        assert balances() == opening
        batch = {"batch_key": "acceptance-batch", "beer_id": 1,
                 "brew_date": "2026-12-05", "transfer_date": "2026-12-20",
                 "ready_date": "2026-12-25", "brewhouse_id": 1,
                 "fermenter_id": 2, "brite_id": 7, "draft_ml": 600000, "can_ml": 100000}
        url = "/api/production/batches"
        assert client.post(url, json=batch, headers=HEADERS).status_code == 201
        assert balances() == opening
        assert draft_forecast()["scheduled_receipts"][0]["volume_ml"] == 600000
        for stage in ("brewing", "fermenting", "conditioning"):
            assert client.post(url + "/1/status", json={"status": stage}, headers=HEADERS).status_code == 200
            assert balances() == opening
        actual = {"draft_ml": 500000, "can_ml": 90000}
        for _ in range(2):
            assert client.post(url + "/1/complete", json=actual, headers=HEADERS).status_code == 200
            assert balances() == {"draft": opening["draft"] + 500000, "can": 90000}
        assert not draft_forecast()["scheduled_receipts"]
        assert len(client.get("/api/inventory/events").json()) == 4
        assert client.get(url).json()[0]["status"] == "completed"


def test_add_equipment_and_preserve_existing_vessel_ids(tmp_path):
    with TestClient(create_app(tmp_path / "db")) as client:
        url = "/api/production/equipment"
        original = client.get(url).json()
        vessel = {"name": " FV 6 ", "kind": "fermenter", "capacity_ml": 1173478}
        response = client.post(url, json=vessel, headers=HEADERS)
        assert response.status_code == 201
        added = response.json()
        assert added["name"] == "FV 6"
        assert added["kind"] == "fermenter"
        assert added["capacity_ml"] == 1173478
        assert client.post(url, json={**vessel, "name": "fv 6"}, headers=HEADERS).status_code == 409
        for invalid in ({"name": " "}, {"kind": "invalid"}, {"capacity_ml": 0}):
            assert client.post(url, json={**vessel, **invalid}, headers=HEADERS).status_code == 422
        assert client.put(f"{url}/{added['id']}", json={"capacity_ml": 821434, "active": False}, headers=HEADERS).status_code == 200
        result = client.get(url).json()
        assert result[:-1] == original
        assert not result[-1]["active"]
