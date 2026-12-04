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
        assert result["invalid_receipt_count"] == 3
        assert result["receipt_watermark"] == "watermark"
        assert len(client.get("/api/inventory/events").json()) == 3
        assert post(event_key="count2", occurred_at="2026-01-04T00:00:00Z",volume_ml=500).status_code == 201
        assert client.get("/api/inventory").json()["stocks"][0]["volume_ml"] == 500
        assert post(event_key="loss", kind="waste", occurred_at="2026-01-05T00:00:00Z",volume_ml=-600).status_code == 201
        assert client.get("/api/inventory").json()["stocks"][0]["negative_stock"]
