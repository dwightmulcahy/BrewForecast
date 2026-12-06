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

def test_edit_delete_restore_manual_inventory_events_with_audit(tmp_path):
    path = tmp_path / "db"
    auth = ("admin", "synthetic-password")
    with TestClient(create_app(path, credentials=auth)) as client:
        def write(method, url, payload):
            return client.request(method, url, auth=auth, headers=HEADERS, json=payload)
        for name in ("Synthetic IPA", "Synthetic Lager"):
            assert write("POST", "/api/beers", {"name":name}).status_code == 201
        def record(key, volume, at, kind="count", beer_id=1):
            body = {"event_key":key, "beer_id":beer_id, "stock_type":"draft",
                    "occurred_at":at, "kind":kind, "volume_ml":volume, "note":"Synthetic event"}
            response = write("POST", "/api/inventory/events", body)
            assert response.status_code == 201
            return response.json(), body
        first, _ = record("start", 10000, "2026-01-01T00:00:00Z")
        delta, _ = record("receipt", 1000, "2026-01-02T00:00:00Z", "packaged")
        second, second_body = record("recount", 20000, "2026-01-03T00:00:00Z")
        waste, _ = record("waste", -500, "2026-01-04T00:00:00Z", "waste")
        stock = lambda beer=1: next(s for s in client.get("/api/inventory", auth=auth).json()["stocks"]
                                    if s["beer_id"] == beer and s["stock_type"] == "draft")["volume_ml"]
        assert stock() == 19500
        url = f"/api/inventory/events/{second['id']}"
        preview = write("POST", url+"/preview", {"expected_revision":1,"action":"delete"})
        assert preview.status_code == 200
        assert preview.json()["impact"][0]["before_ml"] == 19500
        assert preview.json()["impact"][0]["after_ml"] == 10500
        assert stock() == 19500  # Preview MUST roll back.
        assert client.get(url+"/audit", auth=auth).json() == []
        deleted = write("DELETE", url, {"expected_revision":1})
        assert deleted.status_code == 200
        assert deleted.json()["revision"] == 2
        assert deleted.json()["deleted_at"]
        assert stock() == 10500
        assert write("DELETE", url, {"expected_revision":1}).status_code == 409
        assert write("PUT", url, {"expected_revision":2,"event":second_body}).status_code == 409
        restored = write("POST", url+"/restore", {"expected_revision":2})
        assert restored.status_code == 200
        assert restored.json()["revision"] == 3
        assert restored.json()["deleted_at"] is None
        assert stock() == 19500
        proposed = {**second_body, "volume_ml":21000, "note":"Corrected synthetic baseline"}
        edit_preview = write("POST", url+"/preview", {"expected_revision":3,"action":"edit","event":proposed})
        assert edit_preview.status_code == 200
        assert edit_preview.json()["impact"][0]["after_ml"] == 20500
        assert stock() == 19500
        edited = write("PUT", url, {"expected_revision":3, "event":proposed})
        assert edited.status_code == 200
        assert edited.json()["revision"] == 4
        assert stock() == 20500
        assert write("PUT", url, {"expected_revision":3,"event":proposed}).status_code == 409
        audit = client.get(url+"/audit", auth=auth).json()
        assert [a["action"] for a in audit] == ["edit", "restore", "delete"]
        assert all(a["actor"] == "admin" for a in audit)
        assert json.loads(audit[0]["old_event"])["volume_ml"] == 20000
        assert json.loads(audit[0]["new_event"])["volume_ml"] == 21000
        assert write("PUT",url,{"expected_revision":4,"event":{**proposed,"event_key":"changed"}}).status_code == 422
        assert write("POST",url+"/preview",{"expected_revision":4,"action":"edit"}).status_code == 422
        assert write("POST",url+"/restore",{"expected_revision":4}).status_code == 409
        assert write("POST","/api/inventory/events",{
            **second_body, "event_key":"production:9:draft"}).status_code == 422
        with connection(path) as db:
            db.execute("""INSERT INTO stock_events
                (event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at)
                VALUES ('production:9:draft',1,'draft','2026-01-05T00:00:00Z',
                        'packaged',1000,'Synthetic generated','2026-01-05T00:00:00Z')""")
            generated_id = db.execute("SELECT id FROM stock_events WHERE event_key='production:9:draft'").fetchone()[0]
        assert write("DELETE",f"/api/inventory/events/{generated_id}",{"expected_revision":1}).status_code == 403
        assert write("POST",f"/api/inventory/events/{generated_id}/preview",
                     {"expected_revision":1,"action":"delete"}).status_code == 403
        assert write("DELETE",url,{"expected_revision":4}).status_code == 200
        assert client.get(url+"/audit", auth=auth).json()[0]["action"] == "delete"
        # The event remains in the ledger for restoration, not silently erased.
        assert any(e["id"] == second["id"] and e["deleted_at"] for e in
                   client.get("/api/inventory/events",auth=auth).json())
        assert client.request("DELETE",url,headers=HEADERS,json={"expected_revision":4}).status_code == 401
        assert client.request("DELETE",url,auth=auth,json={"expected_revision":4}).status_code == 403


def test_edit_move_event_recalculates_both_stock_streams(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        for name in ("Synthetic A","Synthetic B"):
            assert client.post("/api/beers",headers=HEADERS,json={"name":name}).status_code == 201
        base = {"event_key":"physical","beer_id":1,"stock_type":"draft",
                "occurred_at":"2026-01-01T00:00:00Z","kind":"count","volume_ml":10000,"note":"Synthetic"}
        record = client.post("/api/inventory/events",headers=HEADERS,json=base).json()
        url = f"/api/inventory/events/{record['id']}"
        proposed = {**base,"beer_id":2}
        payload = {"expected_revision":1,"action":"edit","event":proposed}
        preview = client.post(url+"/preview",headers=HEADERS,json=payload)
        assert preview.status_code == 200
        impact = preview.json()["impact"]
        assert len(impact) == 2
        assert any(r["beer_id"]==1 and r["after_ml"] is None for r in impact)
        assert any(r["beer_id"]==2 and r["after_ml"]==10000 for r in impact)
        assert client.put(url,headers=HEADERS,json={"expected_revision":1,"event":proposed}).status_code == 200
        stocks = client.get("/api/inventory").json()["stocks"]
        assert next(s["volume_ml"] for s in stocks if s["beer_id"]==1 and s["stock_type"]=="draft") is None
        assert next(s["volume_ml"] for s in stocks if s["beer_id"]==2 and s["stock_type"]=="draft") == 10000


def test_original_quantity_survives_edits_and_audit(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        client.post("/api/beers", json={"name":"IPA"}, headers=HEADERS)
        base = {"event_key":"original","beer_id":1,"stock_type":"draft",
                "occurred_at":"2026-01-01T00:00:00Z","kind":"adjustment",
                "quantity":"-1.5","unit":"sixtel","note":"Original adjustment"}
        result = client.post("/api/inventory/events",json=base,headers=HEADERS).json()
        assert (result["original_quantity"],result["original_unit"],result["volume_ml"]) == ("-1.5","sixtel",-29337)
        assert client.post("/api/inventory/events",json={**base,"quantity":"-1.50"},headers=HEADERS).status_code == 201
        assert client.post("/api/inventory/events",json={**base,"quantity":"-29337","unit":"ml"},headers=HEADERS).status_code == 409
        endpoint = "/api/inventory/events/"+str(result["id"])
        edited = client.put(endpoint,json={"expected_revision":1,"event":{**base,"quantity":"2.5","unit":"l"}},headers=HEADERS)
        assert edited.status_code == 200
        assert edited.json()["original_unit"] == "l"
        audit = client.get(endpoint+"/audit").json()[0]
        assert json.loads(audit["old_event"])["original_quantity"] == "-1.5"
        assert json.loads(audit["new_event"])["original_quantity"] == "2.5"
        legacy = {k:v for k,v in base.items() if k not in ("quantity","unit")}
        legacy.update(event_key="legacy",volume_ml=100)
        assert client.post("/api/inventory/events",json=legacy,headers=HEADERS).json()["original_unit"] is None
        for day,size in (("2026-07-15",473),("2026-08-15",355)):
            response=client.post("/api/inventory/events",json={**base,"event_key":day,"stock_type":"can","kind":"count","quantity":"2","unit":"can","occurred_at":day+"T12:00:00Z"},headers=HEADERS)
            assert response.status_code == 201
            assert response.json()["volume_ml"] == 2*size
            assert response.json()["original_unit"] == "can"
