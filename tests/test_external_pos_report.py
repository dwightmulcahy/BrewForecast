import json

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection

HEADERS = {"X-BrewForecast-Request": "1"}


def test_external_pos_report(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        identity = client.post("/api/beers", headers=HEADERS,
                               json={"name": "Synthetic beer"}).json()["id"]
        with connection(path) as db:
            db.executemany("INSERT INTO product_mappings VALUES (?,?,?,?)",
                           [("draft",identity,473,"draft"),("can",identity,355,"can")])
            for key, kind, quantity in [("sale","SALE",3),("refund","REFUND",1)]:
                receipt = {"receipt_type":kind,"receipt_date":"2026-09-15T12:00:00Z",
                           "line_items":[{"variant_id":"draft","quantity":quantity},
                                         {"variant_id":"can","quantity":quantity}]}
                db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)",
                           (key,"2026-09-15T12:00:00Z",json.dumps(receipt)))
            db.execute("INSERT INTO sync_state VALUES ('receipts','2026-10-02T12:00:00Z')")
        url = "/api/history/monthly/verification/2026-09-01"
        preview = client.get(url).json()
        assert preview["can_verify"] and preview["status"] == "unverified"
        report = {"month":"2026-09-01","timezone":"America/Costa_Rica",
                  "scope":"all_stores_all_mapped_beer_channels","basis":"net_sales_excluding_cancelled",
                  "reference":"Synthetic independent report", "taproom_pints":2,
                  "distribution_kegs":0,"distribution_cans":2}
        def compare(**changes):
            return client.post(url+"/compare",headers=HEADERS,json={**report,**changes})
        mismatch = compare(taproom_pints=3).json()
        assert not mismatch["matches"] and not mismatch["can_verify"]
        assert float(mismatch["channels"][0]["difference"]) == -1
        assert compare(timezone="UTC").status_code == 422
        assert compare(scope="one_store").status_code == 422
        assert compare(month="2026-08-01").status_code == 422
        assert compare().json()["can_verify"]
        approval = {"fingerprint":preview["fingerprint"],"note":"Synthetic review",
                    "confirmed_complete":True,"external_report":{**report,"distribution_cans":3}}
        assert client.put(url,headers=HEADERS,json=approval).status_code == 422
        assert client.get(url).json()["status"] == "unverified"
        approval["external_report"] = report
        verified = client.put(url,headers=HEADERS,json=approval).json()
        assert verified["status"] == "complete"
        assert verified["confidence"] == "independently_verified"
        with connection(path) as db:
            assert db.execute("SELECT COUNT(*) FROM stock_events").fetchone()[0] == 0
            assert db.execute("SELECT COUNT(*) FROM pos_records").fetchone()[0] == 2
            assert "Synthetic independent report" in db.execute("SELECT note FROM pos_month_verification").fetchone()[0]
