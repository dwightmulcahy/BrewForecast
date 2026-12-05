from datetime import date, datetime, timedelta, timezone
import json
from zoneinfo import ZoneInfo

import pytest

from brewforecast.db import connection, initialize
from brewforecast.forecast import forecasts


def test_channel_forecasts_share_inventory(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    today = date(2025, 5, 1)
    with connection(path) as db:
        db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days) VALUES (1,'Test',19558,400,21,7)")
        db.executemany("INSERT INTO product_mappings VALUES (?,1,?,?)",
                       [("pint",480,"draft"),("keg",19558,"distribution"),("can",355,"can")])
        for i in range(60,0,-1):
            day = today-timedelta(days=i)
            items = [{"variant_id":"pint","quantity":2}]
            if i % 7 == 0:
                items.append({"variant_id":"keg","quantity":1})
            if i == 1:
                items.append({"variant_id":"can","quantity":2})
            payload = {"receipt_type":"SALE","receipt_date":day.isoformat()+"T12:00:00Z","line_items":items}
            db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)",(str(i),"now",json.dumps(payload)))
        result = forecasts(db,now=datetime(2025,5,1,12,tzinfo=timezone.utc),tz=ZoneInfo("UTC"))
        draft = next(r for r in result["forecasts"] if r["stock_type"]=="draft")
        can = next(r for r in result["forecasts"] if r["stock_type"]=="can")
        channels = draft["channel_forecasts"]
        assert channels["draft"]["forecast"]["daily_ml"] == pytest.approx(1000)
        assert channels["distribution"]["forecast"]["daily_ml"] > 0
        assert channels["distribution"]["observed_volume_ml"] == 8*19558
        assert draft["forecast"]["daily_ml"] > 1000
        assert draft["status"] == "missing_count"
        assert can["channel_forecasts"]["can"]["status"] == "insufficient_history"
        assert can["channel_forecasts"]["can"]["forecast"] is None
        db.execute("UPDATE forecast_settings SET include_keg_distribution=0")
        excluded = forecasts(db,now=datetime(2025,5,1,12,tzinfo=timezone.utc),tz=ZoneInfo("UTC"))
        excluded_draft = next(r for r in excluded["forecasts"] if r["stock_type"]=="draft")
        assert excluded["settings"] == {"include_keg_distribution": False}
        assert excluded_draft["forecast"]["daily_ml"] == pytest.approx(1000)
        assert excluded_draft["channel_forecasts"] == channels
        assert excluded_draft["stock_ml"] == draft["stock_ml"]
        db.execute("DELETE FROM pos_records")
        empty = forecasts(db,now=datetime(2025,5,1,12,tzinfo=timezone.utc),tz=ZoneInfo("UTC"))
        assert all(c["status"]=="no_observed_sales" for r in empty["forecasts"] for c in r["channel_forecasts"].values())
