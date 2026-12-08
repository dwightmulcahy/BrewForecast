"""Regression tests for inventory bounds, missing events and reconciliation."""
import json

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection

HEADERS = {"X-BrewForecast-Request": "1"}


def test_format_change_without_history_and_reconciliation_conflict(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        def post(url, body):
            return client.post(url, json=body, headers=HEADERS)
        assert post("/api/beers", {"name": "First"}).status_code == 201
        assert post("/api/beers", {"name": "Second"}).status_code == 201
        changed = {"name": "First", "can_inventory_mode": "on_demand"}
        assert client.put("/api/beers/1", json=changed, headers=HEADERS).status_code == 200
        url = "/api/beers/1/reconciliation"
        payload = {"replacement": changed, "expected": client.get(url).json()["expected"],
                   "draft_ml": 1000, "can_ml": 0, "reason": "Physical stock reconciliation",
                   "confirm_physical_counts": True}
        assert post(url, payload).status_code == 422
        payload["replacement"] = {"name": "Second", "can_inventory_mode": "separate"}
        assert post(url, payload).status_code == 409
        with connection(path) as db:
            assert db.execute("SELECT COUNT(*) FROM stock_events").fetchone()[0] == 0
        assert client.get("/api/beers").json()[0]["can_inventory_mode"] == "on_demand"


def test_mapping_storage_conflict_rolls_back(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        assert client.post("/api/beers", json={"name": "IPA"}, headers=HEADERS).status_code == 201
        with connection(path) as db:
            db.execute("INSERT INTO product_mappings VALUES ('existing',1,473,'draft')")
            db.execute("INSERT INTO pos_records VALUES ('items',?,?,?)",
                       ("mapping-fixture", "now", json.dumps({"variants": [{"variant_id": "new"}, {"variant_id": "existing"}]})))
            db.execute("""CREATE TRIGGER reject_mapping_insert BEFORE INSERT ON product_mappings
                BEGIN SELECT RAISE(ABORT, 'mapping constraint'); END""")
            db.execute("""CREATE TRIGGER reject_mapping_update BEFORE UPDATE ON product_mappings
                BEGIN SELECT RAISE(ABORT, 'mapping constraint'); END""")
        mapping = {"beer_id": 1, "serving_ml": 473, "channel": "draft"}
        response = client.put("/api/pos/mappings/new", json=mapping, headers=HEADERS)
        assert response.status_code == 422
        response = client.post("/api/pos/mappings/existing/correct",
            json={"expected": mapping, "replacement": {**mapping, "serving_ml": 500},
                  "reason": "Correct physical serving volume", "confirm_historical_recalculation": True},
            headers=HEADERS)
        assert response.status_code == 422
        with connection(path) as db:
            assert db.execute("SELECT serving_ml FROM product_mappings").fetchone()[0] == 473
            assert db.execute("SELECT COUNT(*) FROM mapping_audit").fetchone()[0] == 0


def test_missing_inventory_event_and_quantity_limit(tmp_path):
    with TestClient(create_app(tmp_path / "db")) as client:
        assert client.post("/api/beers", json={"name": "IPA"}, headers=HEADERS).status_code == 201
        assert client.get("/api/inventory/events/999/audit").status_code == 404
        assert client.request("DELETE", "/api/inventory/events/999",
            json={"expected_revision": 1}, headers=HEADERS).status_code == 404
        event = {"event_key": "oversize", "beer_id": 1, "stock_type": "draft", "kind": "count",
                 "occurred_at": "2026-01-01T00:00:00Z", "quantity": "100000001",
                 "unit": "ml", "note": "Invalid quantity"}
        assert client.post("/api/inventory/events", json=event, headers=HEADERS).status_code == 422
        assert client.get("/api/inventory/events").json() == []


def test_malformed_catalog_entries_do_not_hide_unmapped_products(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        with connection(path) as db:
            for key, payload in enumerate([[], {"variants": "invalid"},
                {"variants": [None, {"variant_id": "unnamed"},
                              {"variant_id": "named", "sku": "TEST-1"}]}]):
                db.execute("INSERT INTO pos_records VALUES ('items',?,?,?)",
                           (str(key), "now", json.dumps(payload)))
            receipt = {"receipt_type": "SALE", "receipt_date": "2026-01-03T00:00:00Z",
                       "line_items": [{"variant_id": v, "quantity": 1} for v in ("named", "unnamed")]}
            db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)", ("sale", "now", json.dumps(receipt)))
        assert client.get("/api/inventory").json()["unmapped_products"] == [
            {"variant_id": "named", "display_name": "TEST-1"},
            {"variant_id": "unnamed", "display_name": "unnamed"},
        ]
