import json

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection

HEADERS = {"X-BrewForecast-Request": "1"}


def test_catalog(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        assert client.get("/api/beers").json() == []
        assert client.post("/api/beers", json={"name": "IPA"}).status_code == 403
        assert client.post("/api/beers", json={"name": "IPA"}, headers={**HEADERS, "Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert client.post("/api/beers", json={"name": " "}, headers=HEADERS).status_code == 422
        r = client.post("/api/beers", json={"name": "IPA"}, headers=HEADERS)
        assert r.status_code == 201
        beer = r.json()
        assert beer["keg_ml"] == 19558 and beer["loss_bps"] == 400
        assert client.post("/api/beers", json={"name": "IPA"}, headers=HEADERS).status_code == 409
        assert client.post("/api/beers", json={"name": "Stout"}, headers=HEADERS).status_code == 201
        assert client.put("/api/beers/999", json={"name": "Lager"}, headers=HEADERS).status_code == 404
        assert client.put("/api/beers/1", json={"name": "Stout"}, headers=HEADERS).status_code == 409
        assert client.put("/api/beers/1", json={"name": "IPA", "active": False}, headers=HEADERS).status_code == 200
        assert client.get("/api/beers").json()[0]["active"] == 0
        with connection(path) as db:
            db.execute("INSERT INTO pos_records VALUES (?, ?, ?, ?)", ("items", "i", "now", json.dumps({"item_name": "Pint", "variants": [{"variant_id": "v"}, {"id": "w"}, {}]})))
        assert len(client.get("/api/pos/variants").json()) == 2
        mapping = {"beer_id": 1, "serving_ml": 473, "channel": "draft"}
        def put(variant, data):
            return client.put(f"/api/pos/mappings/{variant}", json=data, headers=HEADERS)
        assert put("unknown", mapping).status_code == 404
        assert put("v", {"channel": "draft"}).status_code == 422
        assert put("v", {**mapping, "beer_id": 99}).status_code == 422
        assert put("v", mapping).status_code == 200
        assert put("v", mapping).status_code == 200
        assert put("v", {**mapping, "serving_ml": 500}).status_code == 409
        assert put("w", {**mapping, "channel": "ignored"}).status_code == 422
        assert put("w", {"channel": "ignored"}).status_code == 200
        assert client.get("/api/pos/variants").json()[0]["mapping"]["serving_ml"] == 473


def test_supply_classification(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        with connection(path) as db:
            db.execute("INSERT INTO beers(name,keg_ml,loss_bps,lead_days,safety_days) VALUES ('Legacy',19558,400,21,7)")
        assert client.get("/api/beers").json()[0]["supply_type"] == "house_brewed"
        data = {"name": "Purchased lager", "supply_type": "purchased", "supplier": "Synthetic supplier", "purchase_lead_days": 3}
        created = client.post("/api/beers", json=data, headers=HEADERS)
        assert created.status_code == 201
        identity = created.json()["id"]
        assert client.put(f"/api/beers/{identity}", json={**data, "purchase_lead_days": 5}, headers=HEADERS).status_code == 200
        saved = next(b for b in client.get("/api/beers").json() if b["id"] == identity)
        assert saved["supplier"] == "Synthetic supplier"
        assert saved["supply_type"] == "purchased"
        assert saved["purchase_lead_days"] == 5
        for invalid in ({"supply_type": "other"}, {"purchase_lead_days": -1}, {"purchase_lead_days": 366}):
            assert client.post("/api/beers", json={**data, **invalid}, headers=HEADERS).status_code == 422


def test_beer_sales_formats(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        def create(data):
            return client.post("/api/beers", json=data, headers=HEADERS)
        legacy = create({"name": "Legacy"}).json()
        assert legacy["draft_enabled"] and legacy["can_enabled"]
        assert legacy["can_inventory_mode"] == "separate"
        purchased = {"name": "Purchased cans", "supply_type": "purchased",
                     "draft_enabled": False, "can_enabled": True, "can_ml": 473}
        result = create(purchased)
        assert result.status_code == 201
        identity = result.json()["id"]
        assert not result.json()["draft_enabled"]
        assert client.put(f"/api/beers/{identity}", json={**purchased, "can_ml": 355}, headers=HEADERS).status_code == 200
        assert next(b for b in client.get("/api/beers").json() if b["id"] == identity)["can_ml"] == 355
        for invalid in ({"draft_enabled": False, "can_enabled": False},
                        {"supply_type": "purchased", "can_inventory_mode": "on_demand"},
                        {"can_enabled": False, "can_inventory_mode": "on_demand"},
                        {"can_ml": 0}, {"can_loss_bps": 10000}):
            assert create({"name": "Invalid", **invalid}).status_code == 422
        assert create({"name": "House", "can_inventory_mode": "on_demand"}).status_code == 201
        with connection(path) as db:
            db.execute("INSERT INTO product_mappings VALUES (?, ?, ?, ?)", ("synthetic", legacy["id"], 473, "draft"))
        assert client.put(f"/api/beers/{legacy['id']}", json={"name": "Legacy", "can_inventory_mode": "on_demand"}, headers=HEADERS).status_code == 409


def test_supply_type_change_requires_reconciliation(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        beer = client.post("/api/beers", json={"name": "Synthetic house"},
                           headers=HEADERS).json()
        identity = beer["id"]
        with connection(path) as db:
            db.execute("INSERT INTO product_mappings VALUES (?, ?, ?, ?)",
                       ("synthetic", identity, 473, "draft"))
        replacement = {"name": "Synthetic house", "supply_type": "purchased"}
        result = client.put(f"/api/beers/{identity}", json=replacement, headers=HEADERS)
        assert result.status_code == 409
        assert client.get("/api/beers").json()[0]["supply_type"] == "house_brewed"
        with connection(path) as db:
            assert db.execute("SELECT beer_id FROM product_mappings").fetchone()[0] == identity
