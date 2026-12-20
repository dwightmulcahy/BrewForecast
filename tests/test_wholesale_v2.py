from datetime import datetime, timedelta, timezone
import json

from fastapi.testclient import TestClient
from brewforecast.api import create_app
from brewforecast.db import connection
from brewforecast.wholesale import V2_PATH, SnapshotV2, project_v2

TOKEN="integration-fixture-"*3
AUTH=("admin","test")
HEADERS={"Authorization":"Bearer "+TOKEN,"X-BrewForecast-Request":"1"}


def test_v2_dated_commitments_expiry_reconciliation_and_freshness(tmp_path,monkeypatch):
    path=tmp_path/"db"
    now=datetime.now(timezone.utc)
    monkeypatch.setenv("BREWFORECAST_WHOLESALE_TOKEN",TOKEN)
    event={"event_id":"order","variant_id":"can","quantity":2,"package":"can","state":"committed","delivery_date":"2026-12-25"}
    with TestClient(create_app(path,credentials=AUTH)) as client:
        def post(*events):
            return client.post(V2_PATH,headers=HEADERS,json={"events":list(events)})
        assert client.post(V2_PATH,auth=AUTH,json={"events":[]}).status_code==401
        assert client.post(V2_PATH,headers={"Authorization":"Bearer "+TOKEN},json={"events":[]}).status_code==403
        assert post(event).status_code==422
        assert post(event,{**event,"quantity":3}).status_code==409
        assert post({**event,"state":"reserved"}).status_code==422
        assert post({**event,"delivery_date":"2026-02-30"}).status_code==422
        assert post({**event,"delivery_date":"2026-W01-1"}).status_code==422
        assert post({**event,"expires_at":"2026-12-01T00:00:00"}).status_code==422
        with connection(path) as db:
            db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days,can_inventory_mode,can_loss_bps) VALUES(1,'IPA',19558,0,21,7,'on_demand',500)")
            db.executemany("INSERT INTO product_mappings VALUES (?,1,?,?)",[("can",473,"can"),("draft",473,"draft"),("dist",19558,"distribution")])
            db.execute("INSERT INTO variant_serving_history VALUES ('can','2026-12-20',355,'Verified size','now')")
            db.execute("INSERT INTO stock_events(event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at) VALUES ('opening',1,'draft',?,'count',50000,'opening',?)",(now.isoformat(),now.isoformat()))
            db.execute("INSERT INTO sync_state VALUES('receipts',?)",(now.isoformat(),))
        assert post({**event,"package":"draft"}).status_code==422
        report=post(event,event,{**event,"event_id":"reserved","state":"reserved","expires_at":(now+timedelta(days=1)).isoformat()},
                    {**event,"event_id":"expired","state":"reserved","expires_at":(now-timedelta(days=1)).isoformat()},
                    {**event,"event_id":"potential","state":"potential","probability_pct":50}).json()
        assert report["fresh"] and report["reservation_mode"]=="caller_snapshot_only"
        assert [row["state"] for row in report["demand"]]==["committed","reserved","expired","potential"]
        assert report["demand"][0]["commercial_ml"]==710
        assert report["demand"][0]["physical_ml"]==747
        assert report["demand"][-1]["anticipated_ml"]==373.5
        assert report["stocks"]==[{"beer_id":1,"stock_type":"draft","physical_ml":50000,"committed_ml":1494,"available_to_promise_ml":48506}]
        with connection(path) as db:
            db.execute("UPDATE sync_state SET watermark='2000-01-01T00:00:00Z'")
        assert post(event).json()["stocks"][0]["available_to_promise_ml"] is None
        with connection(path) as db:
            db.execute("UPDATE sync_state SET watermark=?",(now.isoformat(),))
            def receipt(key,**changes):
                payload={"receipt_type":"SALE","receipt_date":(now-timedelta(days=1)).isoformat(),"line_items":[{"variant_id":"can","quantity":2},{"variant_id":"draft","quantity":1}],**changes}
                db.execute("INSERT INTO pos_records VALUES('receipts',?,'now',?)",(key,json.dumps(payload)))
            receipt("valid")
            receipt("cancel",cancelled_at="yes")
            receipt("badqty",line_items=[{"variant_id":"can","quantity":"NaN"}])
            receipt("baddecimal",line_items=[{"variant_id":"can","quantity":"oops"}])
            receipt("baddate",receipt_date="bad")
        matched={**event,"receipt":"valid"}
        assert post(matched).json()["demand"][0]["state"]=="fulfilled"
        conflict=post(matched,{**matched,"event_id":"second"}).json()["demand"]
        assert all(row["committed_ml"]==747 and row["reconciliation_required"] for row in conflict)
        for key in ("cancel","badqty","baddecimal","baddate","missing"):
            assert not post({**event,"receipt":key}).json()["demand"][0]["pos_matched"]
        assert post({**matched,"state":"cancelled"}).json()["demand"][0]["state"]=="cancelled"
        assert post({**event,"state":"fulfilled"}).json()["demand"][0]["reconciliation_required"]
        with connection(path) as db:
            db.execute("UPDATE beers SET can_enabled=0 WHERE id=1")
        assert post(event).status_code==422
        with connection(path) as db:
            assert db.execute("SELECT count(*) FROM stock_events").fetchone()[0]==1
            assert db.execute("SELECT count(*) FROM pos_records").fetchone()[0]==5


def test_v2_unknown_and_separate_stock(tmp_path,monkeypatch):
    from brewforecast.db import initialize
    from brewforecast.wholesale import stock_fresh
    now=datetime.now(timezone.utc)
    path=tmp_path/"db";initialize(path)
    with connection(path) as db:
        db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days) VALUES(1,'IPA',19558,0,21,7)")
        db.execute("INSERT INTO product_mappings VALUES ('can',1,355,'can')")
        db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days,active) VALUES(2,'Retired',19558,0,21,7,0)")
    event={"event_id":"test","variant_id":"can","quantity":1,"package":"can","state":"committed","delivery_date":"2026-12-25"}
    snapshot=SnapshotV2(events=[event])
    result=project_v2(path,snapshot,now=now)
    assert not result["fresh"] and result["demand"][0]["stock_type"]=="can"
    fresh={"receipt_watermark":now.isoformat(),"unmapped_variants":[],"invalid_receipt_count":0}
    assert stock_fresh(fresh,now)
    assert not stock_fresh({**fresh,"receipt_watermark":(now+timedelta(days=1)).isoformat()},now)
    assert not stock_fresh({**fresh,"unmapped_variants":["unknown"]},now)
    assert not stock_fresh({**fresh,"invalid_receipt_count":1},now)
    with connection(path) as db:
        db.execute("INSERT INTO sync_state VALUES('receipts',?)",(now.isoformat(),))
    result=project_v2(path,snapshot,now=now)
    assert result["fresh"] and all(stock["available_to_promise_ml"] is None for stock in result["stocks"])
    assert {stock["beer_id"] for stock in result["stocks"]} == {1}
