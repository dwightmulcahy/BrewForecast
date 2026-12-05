import json

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection

HEADERS = {"X-BrewForecast-Request": "1"}


def test_inventory(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        client.post("/api/beers", json={"name":"IPA"}, headers=HEADERS)
        assert client.get("/api/inventory").json()["stocks"][0]["volume_ml"] is None
        event = {"event_key":"count1","beer_id":1,"stock_type":"draft",
                 "occurred_at":"2026-01-01T00:00:00Z","kind":"count","volume_ml":19558,"note":"Opening stock"}
        def post(**changes):
            return client.post("/api/inventory/events", json={**event, **changes}, headers=HEADERS)
        assert post().status_code == 201
        assert post().status_code == 201
        assert post(volume_ml=1).status_code == 409
        assert post(event_key="unknown", beer_id=99).status_code == 404
        assert post(event_key="future", occurred_at="2099-01-01T00:00:00Z").status_code == 422
        assert post(event_key="negative", volume_ml=-1).status_code == 422
        assert post(event_key="badpack", kind="packaged", volume_ml=0).status_code == 422
        assert post(event_key="badwaste", kind="waste", volume_ml=1).status_code == 422
        assert post(event_key="badadj", kind="adjustment", volume_ml=0).status_code == 422
        assert post(event_key="waste", kind="waste", volume_ml=-100, occurred_at="2026-01-02T00:00:00Z").status_code == 201
        assert post(event_key="pack", kind="packaged", volume_ml=1000, occurred_at="2026-01-02T00:00:00Z").status_code == 201
        with connection(path) as db:
            db.execute("INSERT INTO product_mappings VALUES ('v',1,473,'draft')")
            db.execute("INSERT INTO product_mappings VALUES ('food',NULL,0,'ignored')")
            db.execute("INSERT INTO product_mappings VALUES ('can',1,355,'can')")
            def sale(key, **changes):
                payload = {"receipt_type":"SALE","receipt_date":"2026-01-03T00:00:00Z","line_items":[{"variant_id":"v","quantity":2},{"variant_id":"food","quantity":1},{"variant_id":"unknown","quantity":1},{"variant_id":"can","quantity":1}], **changes}
                db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)",(key,"now",json.dumps(payload)))
            sale("1")
            sale("old",receipt_date="2025-12-31T00:00:00Z")
            sale("cancel",cancelled_at="2026-01-04T00:00:00Z")
            sale("refund",receipt_type="REFUND")
            sale("badtype",receipt_type="OTHER")
            sale("baddate",receipt_date="bad")
            sale("badqty",line_items=[{"variant_id":"v","quantity":"NaN"}])
            db.execute("INSERT INTO sync_state VALUES ('receipts','watermark')")
        result = client.get("/api/inventory").json()
        assert result["stocks"][0]["volume_ml"] == 19558+900-946
        assert result["stocks"][1]["volume_ml"] is None
        assert result["unmapped_variants"] == ["unknown"]
        assert result["unmapped_products"] == [{"variant_id": "unknown", "display_name": "unknown"}]
        assert result["invalid_receipt_count"] == 3
        assert result["receipt_watermark"] == "watermark"
        assert len(client.get("/api/inventory/events").json()) == 3
        assert post(event_key="count2", occurred_at="2026-01-04T00:00:00Z",volume_ml=500).status_code == 201
        assert client.get("/api/inventory").json()["stocks"][0]["volume_ml"] == 500
        assert post(event_key="loss", kind="waste", occurred_at="2026-01-05T00:00:00Z",volume_ml=-600).status_code == 201
        assert client.get("/api/inventory").json()["stocks"][0]["negative_stock"]


def test_unmapped_names_resolve_from_synced_pos_catalog(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        with connection(path) as db:
            item = {"item_name": "Synthetic Pale Ale", "variants": [
                {"variant_id": "named-variant", "sku": "PA-01", "option1_value": "Pint"},
                {"variant_id": "irrelevant", "sku": "UNUSED"}]}
            db.execute("INSERT INTO pos_records VALUES ('items',?,?,?)",
                       ("catalog-1", "now", json.dumps(item)))
            db.execute("INSERT INTO pos_records VALUES ('items',?,?,?)",
                       ("malformed", "now", "invalid JSON"))
            receipt = {"receipt_type": "SALE", "receipt_date": "2026-01-03T00:00:00Z",
                       "line_items": [{"variant_id": "named-variant", "quantity": 1},
                                      {"variant_id": "missing-name", "quantity": 1}]}
            db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)",
                       ("receipt-1", "now", json.dumps(receipt)))
        result = client.get("/api/inventory").json()
        assert result["unmapped_variants"] == ["missing-name", "named-variant"]
        assert result["unmapped_products"] == [
            {"variant_id": "missing-name", "display_name": "missing-name"},
            {"variant_id": "named-variant", "display_name": "Synthetic Pale Ale · PA-01 · Pint"},
        ]

def test_unit_quantities_are_converted_once_using_local_effective_date(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        assert client.post("/api/beers", json={"name":"Synthetic Unit Test"}, headers=HEADERS).status_code == 201
        base = {"beer_id":1,"stock_type":"draft","kind":"count",
                "occurred_at":"2026-01-03T00:00:00Z","note":"Synthetic count"}
        def record(key, **changes):
            data = {**base, "event_key":key, **changes}
            return client.post("/api/inventory/events", json=data, headers=HEADERS)
        assert record("sixtel", quantity="1.5", unit="sixtel").json()["volume_ml"] == 29337
        assert record("bbl", quantity="0.5", unit="bbl").json()["volume_ml"] == 58674
        assert record("liter", quantity="0.1234", unit="l").json()["volume_ml"] == 123
        assert record("milliliter", quantity="10.5", unit="ml").json()["volume_ml"] == 11
        assert record("waste", kind="waste", quantity="0.25", unit="sixtel").json()["volume_ml"] == -4890
        assert record("negative-adjust", kind="adjustment", quantity="-0.5", unit="sixtel").json()["volume_ml"] == -9779
        assert record("old-can", stock_type="can", quantity="12", unit="can",
                      occurred_at="2026-08-01T03:00:00Z").json()["volume_ml"] == 5676
        assert record("new-can", stock_type="can", quantity="12", unit="can",
                      occurred_at="2026-08-01T07:00:00Z").json()["volume_ml"] == 4260
        assert record("idempotent", quantity="1", unit="sixtel").json()["volume_ml"] == 19558
        assert record("idempotent", quantity="1", unit="sixtel").status_code == 201
        for key, changes in [
            ("missing-unit", {"quantity":"1"}),
            ("ambiguous", {"quantity":"1","unit":"sixtel","volume_ml":19558}),
            ("bad-stock", {"stock_type":"can","quantity":"1","unit":"bbl"}),
            ("bad-can", {"quantity":"1","unit":"can"}),
            ("bad-count", {"quantity":"-1","unit":"sixtel"}),
            ("negative-waste", {"kind":"waste","quantity":"-1","unit":"sixtel"}),
            ("zero-waste", {"kind":"waste","quantity":"0","unit":"l"}),
            ("zero-adjust", {"kind":"adjustment","quantity":"0","unit":"l"}),
            ("huge", {"quantity":"1000","unit":"bbl"}),
            ("bad-quantity", {"quantity":"NaN","unit":"sixtel"}),
        ]:
            assert record(key, **changes).status_code == 422, key
        assert len(client.get("/api/inventory/events").json()) == 9
