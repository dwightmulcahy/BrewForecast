from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json

from fastapi import HTTPException
from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection, initialize
from brewforecast.reservations import PATH, ReservationRequest, reserve


AUTH = ("admin", "test")
TOKEN = "test-reservation-token-" * 3
HEADERS = {"Authorization": "Bearer " + TOKEN, "X-BrewForecast-Request": "1"}


def seed(path, now):
    initialize(path)
    with connection(path) as db:
        db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days) VALUES(1,'IPA',19558,0,21,7)")
        db.execute("INSERT INTO product_mappings VALUES ('keg',1,19558,'distribution')")
        db.execute("INSERT INTO stock_events(event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at) VALUES ('opening',1,'draft',?,'count',40000,'opening',?)", (now.isoformat(),now.isoformat()))
        db.execute("INSERT INTO sync_state VALUES ('receipts',?)", (now.isoformat(),))


def event(now, **changes):
    return {"event_id":"order","variant_id":"keg","quantity":1,"package":"sixtel","state":"reserved",
            "delivery_date":"2027-01-03","expires_at":(now+timedelta(days=1)).isoformat(),**changes}


def test_reservations_lifecycle(tmp_path,monkeypatch):
    monkeypatch.setenv("BREWFORECAST_WHOLESALE_TOKEN",TOKEN)
    now=datetime.now(timezone.utc)
    path=tmp_path/"db"
    seed(path,now)
    with TestClient(create_app(path,credentials=AUTH)) as client:
        def put(e, commitments=()):
            return client.post(PATH,headers=HEADERS,json={"event":e,"commitments":{"events":list(commitments)}})
        def preview(*events):
            return client.post(PATH+"/preview",headers=HEADERS,json={"events":list(events)})
        def change(action,receipt="",event_id="order"):
            return client.post(PATH+"/transition",headers=HEADERS,json={"event_id":event_id,"action":action,"receipt":receipt})
        item=event(now)
        body={"event":item,"commitments":{"events":[]}}
        assert client.post(PATH,auth=AUTH,json=body).status_code==401
        assert client.post(PATH,headers={"Authorization":"Bearer "+TOKEN},json=body).status_code==403
        assert put(event(now,state="committed")).status_code==422
        assert put(event(now,receipt="sale")).status_code==422
        assert put(event(now,expires_at=(now-timedelta(days=1)).isoformat())).status_code==422
        assert put(event(now,expires_at=(now+timedelta(days=31)).isoformat())).status_code==422
        assert change("cancel",event_id="missing").status_code==404
        with connection(path) as db:
            db.execute("UPDATE sync_state SET watermark='2000-01-01T00:00:00Z'")
        assert put(item).status_code==409
        with connection(path) as db:
            db.execute("UPDATE sync_state SET watermark=?", (now.isoformat(),))
        over=event(now,event_id="existing",state="committed",quantity=2)
        assert put(item,[over]).status_code==409
        assert put(item,[over,{**over,"quantity":1}]).status_code==409
        report=put(item).json()
        assert report["reservation_mode"]=="durable_and_caller_snapshot"
        assert report["stocks"][0]["available_to_promise_ml"]==20442
        assert put(item).status_code==200
        assert put({**item,"quantity":2}).status_code==409
        same={**item,"state":"committed"}
        assert preview(same).json()["stocks"][0]["committed_ml"]==19558
        assert preview({**same,"quantity":2}).status_code==409
        assert preview(same,{**same,"quantity":2}).status_code==409
        assert preview(event(now,event_id="another",state="committed")).json()["stocks"][0]["committed_ml"]==39116
        assert put(event(now,event_id="second",quantity=2)).status_code==409
        assert change("cancel",receipt="bad").status_code==422
        assert change("fulfill").status_code==422
        assert change("fulfill","missing").status_code==409
        assert put(event(now,event_id="second")).status_code==200
        with connection(path) as db:
            sale={"receipt_type":"SALE","receipt_date":now.isoformat(),"line_items":[{"variant_id":"keg","quantity":1}]}
            db.execute("INSERT INTO pos_records VALUES ('receipts','sale',?,?)",(now.isoformat(),json.dumps(sale)))
        assert change("fulfill","sale").json()["state"]=="fulfilled"
        assert change("fulfill","sale").status_code==200
        assert change("cancel").status_code==409
        assert change("fulfill","sale",event_id="second").status_code==409
        assert change("cancel",event_id="second").json()["state"]=="cancelled"
        assert change("cancel",event_id="second").status_code==200
        assert preview(event(now,event_id="second",state="committed")).json()["demand"][1]["state"]=="committed"
        with connection(path) as db:
            sale["cancelled_at"]=now.isoformat()
            db.execute("UPDATE pos_records SET payload=? WHERE record_id='sale'",(json.dumps(sale),))
        assert preview().json()["stocks"][0]["available_to_promise_ml"] is None
        with connection(path) as db:
            assert db.execute("SELECT count(*) FROM stock_events").fetchone()[0]==1
            assert db.execute("SELECT count(*) FROM wholesale_reservations").fetchone()[0]==2
    with TestClient(create_app(path,credentials=AUTH)) as restarted:
        report=restarted.post(PATH+"/preview",headers=HEADERS,json={"events":[]}).json()
        assert [r["state"] for r in report["demand"]]==["fulfilled","cancelled"]


def test_atomic_concurrent_reservation_and_expiry(tmp_path):
    from brewforecast.reservations import preview
    from brewforecast.wholesale import SnapshotV2
    now=datetime.now(timezone.utc)
    path=tmp_path/"db"
    seed(path,now)
    def attempt(key):
        req=ReservationRequest(event=event(now,event_id=key,quantity=2),commitments={"events":[]})
        try:
            return reserve(path,req,now=now)["demand"][0]["event_id"]
        except HTTPException as exc:
            assert exc.status_code==409
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        winners=list(pool.map(attempt,["a","b"]))
    assert len([w for w in winners if w])==1
    key=next(w for w in winners if w)
    future=now+timedelta(days=2)
    with connection(path) as db:
        db.execute("UPDATE sync_state SET watermark=?",(future.isoformat(),))
    assert preview(path,SnapshotV2(events=[]),now=future)["demand"][0]["state"]=="expired"
    matching=event(now,event_id=key,quantity=2,state="committed")
    assert preview(path,SnapshotV2(events=[matching]),now=future)["demand"][0]["state"]=="committed"
    assert reserve(path,ReservationRequest(event=event(now,event_id="new",quantity=2,expires_at=(future+timedelta(days=1)).isoformat()),commitments={"events":[]}),now=future)["stocks"][0]["available_to_promise_ml"]==884
