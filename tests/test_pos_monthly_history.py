from datetime import datetime, timezone
import json

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection, initialize
from brewforecast.pos_monthly_history import pos_monthly_observations, reconcile_months


def test_pos_monthly_net_and_reconciliation(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    now = datetime(2026, 8, 3, tzinfo=timezone.utc)
    with connection(path) as db:
        db.execute("INSERT INTO beers(name,keg_ml,loss_bps,lead_days,safety_days) VALUES ('Test',19558,400,21,7)")
        for variant, channel, size in (("d", "draft", 473), ("c", "can", 355), ("k", "distribution", 19558)):
            db.execute("INSERT INTO product_mappings(variant_id,beer_id,channel,serving_ml) VALUES (?,1,?,?)",
                       (variant, channel, size))
        db.execute("INSERT INTO product_mappings(variant_id,channel,serving_ml) VALUES ('ignored','ignored',0)")
        def receipt(identity, day, kind, lines, **extra):
            data = {"receipt_date": day, "receipt_type": kind,
                    "line_items": [{"variant_id": v, "quantity": q} for v, q in lines], **extra}
            db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)",
                       (identity, "2026-08-03T00:00:00Z", json.dumps(data)))
        receipt("1", "2026-08-01T05:59:00Z", "SALE", [("c", 2), ("d", 1), ("k", 1)])
        receipt("2", "2026-08-01T06:00:00Z", "SALE", [("c", 4), ("ignored", 1), ("unknown", 1), ("d", "bad"), ("d", -1)])
        receipt("3", "2026-08-02T12:00:00Z", "REFUND", [("c", -1)])
        receipt("4", "2026-08-02T12:00:00Z", "SALE", [("c", 99)], cancelled_at="yes")
        receipt("5", "invalid", "SALE", [])
        receipt("6", "2026-08-04T12:00:00Z", "SALE", [])
        receipt("7", "2026-08-02T12:00:00Z", "OTHER", [])
        db.execute("INSERT INTO sync_state VALUES ('receipts','2026-08-03T00:00:00Z')")
        result = pos_monthly_observations(db, now=now)
        july, august = result["rows"]
        assert july["month"] == "2026-07-01"
        assert july["distribution_can_ml"] == 946
        assert july["total_ml"] == 20977
        assert july["status"] == "unverified"
        assert august["distribution_cans"] == 3
        assert august["distribution_can_ml"] == 1065
        assert august["status"] == "partial"
        assert august["unmapped_lines"] == 1
        assert august["invalid_lines"] == 2
        assert result["invalid_receipts"] == 3
        assert result["last_successful_sync"] == "2026-08-03T00:00:00Z"
        assert not august["eligible_for_seasonality"]
        merged = reconcile_months([{"month": july["month"], "total_ml": 123}], result["rows"])
        assert merged[0]["total_ml"] == 123
        assert merged[0]["source"] == "csv"
        assert merged[0]["pos_observation"] == july
        assert merged[1] == august
        assert db.execute("SELECT COUNT(*) FROM stock_events").fetchone()[0] == 0


def test_unified_empty_api(tmp_path):
    with TestClient(create_app(tmp_path / "db", credentials=("admin", "secret"))) as client:
        url = "/api/history/monthly/unified"
        assert client.get(url).status_code == 401
        assert client.get(url, auth=("admin", "secret")).json() == {
            "rows": [], "last_successful_sync": None, "invalid_receipts": 0,
            "coverage": "unverified"}


def test_explicit_verification_zero_and_invalidation(tmp_path):
    path = tmp_path / "db"
    auth = ("admin", "secret")
    headers = {"X-BrewForecast-Request": "1"}
    url = "/api/history/monthly/verification/2025-01-01"
    with TestClient(create_app(path, credentials=auth)) as client:
        assert client.get(url).status_code == 401
        assert client.get(url, auth=auth).json()["can_verify"] is False
        with connection(path) as db:
            db.execute("INSERT INTO sync_state VALUES ('receipts','2025-02-02T00:00:00Z')")
        row = client.get(url, auth=auth).json()
        assert row["can_verify"] is True
        payload = {"fingerprint": row["fingerprint"], "note": "Compared with complete external POS report", "confirmed_complete": True}
        assert client.put(url, auth=auth, json=payload).status_code == 403
        assert client.put(url, auth=auth, headers=headers, json={**payload, "confirmed_complete": False}).status_code == 422
        assert client.put(url, auth=auth, headers=headers, json={**payload, "fingerprint": "0"*64}).status_code == 409
        result = client.put(url, auth=auth, headers=headers, json=payload).json()
        assert result["status"] == "complete"
        assert result["confirmed_zero"] is True
        assert result["eligible_for_seasonality"] is True
        assert client.get("/api/history/monthly/unified", auth=auth).json()["rows"][0]["confirmed_zero"]
        with connection(path) as db:
            data = {"receipt_date": "2025-01-02T12:00:00Z", "receipt_type": "SALE",
                    "line_items": [{"variant_id": "unknown", "quantity": 1}]}
            db.execute("INSERT INTO pos_records VALUES ('receipts','late','2025-02-03',?)", (json.dumps(data),))
        row = client.get(url, auth=auth).json()
        assert row["status"] == "unverified"
        assert not row["can_verify"]
        assert row["unmapped_products"] == [{"variant_id":"unknown","item_name":None,
            "variant_name":None,"sku":None,"line_count":1,"first_day":"2025-01-02","last_day":"2025-01-02"}]
        assert client.delete(url, auth=auth, headers=headers).json() == {"revoked": True}
        assert client.get("/api/history/monthly/verification/2025-01-02", auth=auth).status_code == 422


def test_receipt_evidence_changes_even_if_totals_match(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    now = datetime(2026, 8, 3, tzinfo=timezone.utc)
    with connection(path) as db:
        db.execute("INSERT INTO sync_state VALUES ('receipts','2026-08-03T00:00:00Z')")
        data = {"receipt_date": "2026-07-02T12:00:00Z", "receipt_type": "SALE",
                "cancelled_at": "2026-07-02T13:00:00Z", "line_items": []}
        db.execute("INSERT INTO pos_records VALUES ('receipts','r1','2026-07-02',?)", (json.dumps(data),))
        original = pos_monthly_observations(db, now=now)["rows"][0]
        db.execute("INSERT INTO pos_month_verification VALUES (?,?,?,?)",
                   (original["month"], original["fingerprint"], now.isoformat(), "External report checked"))
        assert pos_monthly_observations(db, now=now)["rows"][0]["status"] == "complete"
        data["cancelled_at"] = "2026-07-02T14:00:00Z"
        db.execute("UPDATE pos_records SET payload=? WHERE record_id='r1'", (json.dumps(data),))
        changed = pos_monthly_observations(db, now=now)["rows"][0]
        assert changed["total_ml"] == original["total_ml"] == 0
        assert changed["fingerprint"] != original["fingerprint"]
        assert changed["status"] == "unverified"
        assert changed["confidence"] == "observed"


def test_verified_months_feed_seasonality_without_overlap(tmp_path):
    from brewforecast.pos_monthly_history import eligible_monthly_rows
    from brewforecast.historical_seasonality import historical_profiles
    from brewforecast.historical_backtest import historical_backtest
    from datetime import date
    path = tmp_path / "db"
    initialize(path)
    with connection(path) as db:
        db.execute("INSERT INTO beers(name,keg_ml,loss_bps,lead_days,safety_days) VALUES ('Test',19558,400,21,7)")
        db.execute("INSERT INTO product_mappings(variant_id,beer_id,channel,serving_ml) VALUES ('draft',1,'draft',473)")
        db.execute("INSERT INTO sync_state VALUES ('receipts','2025-02-02T00:00:00Z')")
        for year in (2023, 2024):
            for month in range(1, 13):
                key = f"{year}-{month:02d}-01"
                data = {"receipt_date": key+"T12:00:00Z", "receipt_type": "SALE",
                        "line_items": [{"variant_id": "draft", "quantity": month}]}
                db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)", (key,key,json.dumps(data)))
        assert len(eligible_monthly_rows(db)) == 24
        observations = pos_monthly_observations(db)["rows"]
        for row in observations[:-1]:
            db.execute("INSERT INTO pos_month_verification VALUES (?,?,?,?)",
                       (row["month"],row["fingerprint"],"2025-02-02","External report checked"))
        assert len(eligible_monthly_rows(db)) == 24
        assert historical_profiles(db,date(2025,1,1))["taproom"]["factors"] is not None
        last = observations[-1]
        db.execute("INSERT INTO pos_month_verification VALUES (?,?,?,?)",
                   (last["month"],last["fingerprint"],"2025-02-02","External report checked"))
        assert historical_profiles(db,date(2025,1,1))["taproom"]["years"] == [2023,2024]
        db.execute("INSERT INTO monthly_sales VALUES ('2023-01-01',99,0,0,473,19558,473,'2025-02-02')")
        rows = eligible_monthly_rows(db)
        assert len(rows) == 24
        assert rows[0]["taproom_pints"] == 99
        assert rows[0]["source"] == "csv"
        assert historical_backtest(db,date(2025,1,1))["taproom"]["models"] is None
        db.execute("DELETE FROM pos_month_verification WHERE month='2024-12-01'")
        assert historical_profiles(db,date(2025,1,1))["taproom"]["factors"] is not None


def test_auto_reconcile_and_blockers(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    now = datetime(2026, 12, 7, tzinfo=timezone.utc)
    with connection(path) as db:
        db.execute("INSERT INTO product_mappings(variant_id,channel,serving_ml) VALUES ('food','ignored',0)")
        db.execute("INSERT INTO sync_state VALUES ('receipts','2026-12-06T12:00:00Z')")
        for key, day, variant in [("a","2026-08-10","food"),("b","2026-09-02","food"),
                                  ("c","2026-10-02","unknown"),("d","2026-12-01","food")]:
            data = {"receipt_date":day+"T12:00:00Z","receipt_type":"SALE",
                    "line_items":[{"variant_id":variant,"quantity":1}]}
            db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)",(key,day,json.dumps(data)))
        rows = {r["month"]:r for r in pos_monthly_observations(db,now=now)["rows"]}
        assert rows["2026-08-01"]["reconciliation_blockers"] == ["initial_month_coverage_unknown"]
        assert rows["2026-09-01"]["status"] == "reconciled"
        assert rows["2026-09-01"]["eligible_for_seasonality"]
        assert rows["2026-09-01"]["confidence"] == "reconciled"
        assert "confirmed_zero" not in rows["2026-09-01"]
        assert rows["2026-10-01"]["reconciliation_blockers"] == ["unmapped_lines"]
        assert "2026-11-01" not in rows
        assert rows["2026-12-01"]["status"] == "partial"
        assert not rows["2026-12-01"]["eligible_for_seasonality"]
        db.execute("INSERT INTO product_mappings(variant_id,channel,serving_ml) VALUES ('unknown','ignored',0)")
        rows = {r["month"]:r for r in pos_monthly_observations(db,now=now)["rows"]}
        assert rows["2026-10-01"]["status"] == "reconciled"
        assert db.execute("SELECT COUNT(*) FROM pos_month_verification").fetchone()[0] == 0


def test_review_groups_unmapped_products_only_for_requested_month(tmp_path):
    from datetime import date
    path = tmp_path / "db"
    initialize(path)
    with connection(path) as db:
        for key, day, kind, cancelled in [("a","2025-01-02","SALE",False),
                ("b","2025-01-03","REFUND",False),("c","2025-01-04","SALE",True),
                ("d","2025-02-01","SALE",False)]:
            receipt = {"receipt_date":day+"T12:00:00Z","receipt_type":kind,
                "line_items":[{"variant_id":"v","item_name":"Snack","quantity":1}]}
            if cancelled:
                receipt["cancelled_at"] = day+"T13:00:00Z"
            db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)",(key,day,json.dumps(receipt)))
        rows=pos_monthly_observations(db,requested_month=date(2025,1,1))["rows"]
        assert rows[0]["unmapped_lines"] == 2
        assert rows[0]["unmapped_products"][0]["line_count"] == 2
        assert rows[0]["unmapped_products"][0]["item_name"] == "Snack"
        assert rows[0]["unmapped_products"][0]["last_day"] == "2025-01-03"
        assert "unmapped_products" not in rows[1]
        original=pos_monthly_observations(db)["rows"][0]
        assert original["fingerprint"] == rows[0]["fingerprint"]
        db.execute("INSERT INTO product_mappings(variant_id,channel,serving_ml) VALUES ('v','ignored',0)")
        corrected=pos_monthly_observations(db,requested_month=date(2025,1,1))["rows"][0]
        assert corrected["unmapped_products"] == []
        assert corrected["unmapped_lines"] == 0


def test_actual_serving_volumes_are_separate_from_package_equivalents(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    now = datetime(2026, 8, 3, tzinfo=timezone.utc)
    with connection(path) as db:
        db.execute("INSERT INTO beers(name,keg_ml,loss_bps,lead_days,safety_days) VALUES ('Test',19558,400,21,7)")
        db.execute("INSERT INTO product_mappings(variant_id,beer_id,channel,serving_ml) VALUES ('can',1,'can',473)")
        db.execute("INSERT INTO variant_serving_history VALUES ('can','2026-07-15',355,'Confirmed size change','2026-07-15')")
        for key, kind, instant, qty in (
            ('a','SALE','2026-07-15T05:59:00Z',2),
            ('b','SALE','2026-07-15T06:00:00Z',3),
            ('c','REFUND','2026-07-20T12:00:00Z',-1),
        ):
            payload = {"receipt_type":kind,"receipt_date":instant,"line_items":[{"variant_id":"can","quantity":qty}]}
            db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)", (key, instant, json.dumps(payload)))
        original = pos_monthly_observations(db, now=now)["rows"][0]
        assert original["distribution_can_ml"] == 4 * 473
        assert original["receipt_serving_volume"] == {
            "basis":"effective_dated_variant_mapping",
            "actual_sales_ml":{"draft":0,"distribution":0,"can":2011},
            "actual_refunds_ml":{"draft":0,"distribution":0,"can":355},
        }
        db.execute("UPDATE variant_serving_history SET serving_ml=330")
        corrected = pos_monthly_observations(db, now=now)["rows"][0]
        assert corrected["receipt_serving_volume"]["actual_sales_ml"]["can"] == 1936
        assert corrected["fingerprint"] == original["fingerprint"]
