from datetime import date, datetime, timezone
import json
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection, initialize
from brewforecast.forecast import estimate, forecasts, project, select_model


def test_models():
    assert select_model([10] * 13) is None
    model = select_model([10] * 40)
    assert model["daily_ml"] == 10
    assert model["backtest_mae_ml"] == 0
    assert estimate([10] * 40, "weighted") == 10
    today = date(2026, 12, 3)
    assert project(None, 100, 21, 7, today)["status"] == "missing_count"
    assert project(100, 0, 21, 7, today)["status"] == "no_observed_demand"
    assert project(100, 100, 21, 7, today)["status"] == "brew_now"
    result = project(4000, 100, 21, 7, today)
    assert result["brew_date"] == "2026-12-15"
    assert result["reorder_ml"] == 2800


def test_forecast_data(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    now = datetime(2026, 12, 3, 12, tzinfo=timezone.utc)
    tz = ZoneInfo("UTC")
    with connection(path) as db:
        db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days) VALUES (1,'IPA',19558,400,21,7)")
        db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days,active) VALUES (2,'Inactive',19558,400,21,7,0)")
        db.execute("INSERT INTO product_mappings VALUES ('pint',1,480,'draft')")
        db.execute("INSERT INTO product_mappings VALUES ('food',NULL,0,'ignored')")
        def event(key, day, kind, volume):
            db.execute("INSERT INTO stock_events(event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at) VALUES (?,1,'draft',?,?,?,'test',?)",(key,day,kind,volume,day))
        event("zero","2026-11-15T00:00:00+00:00","count",0)
        event("pack","2026-11-18T00:00:00+00:00","packaged",10000)
        event("count","2026-12-02T00:00:00+00:00","count",50000)
        def receipt(key, day, lines, **changes):
            payload = {"receipt_type":"SALE","receipt_date":day,"line_items":lines,**changes}
            db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)",(key,"now",json.dumps(payload)))
        for day in range(1,31):
            receipt(str(day),f"2026-11-{day:02d}T12:00:00Z",[{"variant_id":"pint","quantity":2}])
        receipt("food","2026-11-30T12:00:00Z",[{"variant_id":"food","quantity":1}])
        receipt("unknown","2026-11-30T12:00:00Z",[{"variant_id":"unknown","quantity":1}])
        receipt("bad","bad",[])
        receipt("badqty","2026-11-30T12:00:00Z",[{"variant_id":"pint","quantity":"NaN"},{"variant_id":"pint","quantity":"abc"}])
        receipt("today","2026-12-03T10:00:00Z",[{"variant_id":"pint","quantity":1}])
        receipt("refund","2026-11-30T12:00:00Z",[],receipt_type="REFUND")
        receipt("cancel","2026-11-30T12:00:00Z",[],cancelled_at="yes")
        result = forecasts(db, now=now, tz=tz)
        assert result["stale_sales"]
        assert len(result["forecasts"]) == 2
        draft, can = result["forecasts"]
        assert draft["excluded_stockout_days"] == 4
        assert draft["forecast"]["daily_ml"] > 0
        assert draft["provisional"]
        assert can["status"] == "insufficient_history"
        db.execute("INSERT INTO sync_state VALUES ('receipts','bad')")
        assert forecasts(db,now=now,tz=tz)["stale_sales"]
        db.execute("UPDATE sync_state SET watermark='2026-12-03T11:00:00Z'")
        assert not forecasts(db,now=now,tz=tz)["stale_sales"]


def test_forecast_endpoint(tmp_path):
    with TestClient(create_app(tmp_path / "db")) as client:
        assert client.get("/api/forecasts").json()["forecasts"] == []
