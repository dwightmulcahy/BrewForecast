from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import json

import pytest

from brewforecast.db import connection, initialize
from brewforecast.forecast import forecasts, select_model, project_profile
from brewforecast.hybrid import hybrid_candidate, hybrid_profile


def monthly():
    return [dict(month=f"{year}-{month:02d}-01",
                 taproom_pints=monthrange(year,month)[1]*(3 if month in (12,1,2,3) else 1),
                 distribution_kegs=0,distribution_cans=0,pint_ml=473,keg_ml=19558,can_ml=473)
            for year in (2023,2024,2025) for month in range(1,13)]


def observed(today):
    return [(today-timedelta(days=i), 200 if (today-timedelta(days=i)).month in (12,1,2,3) else 100)
            for i in range(90,0,-1)]


def test_hybrid_candidate_and_leakage():
    today = date(2026,12,15)
    history = observed(today)
    rows = monthly()
    profile = hybrid_profile(history,rows,today,"taproom")
    assert profile is not None
    assert profile[11][0] > profile[6][0]
    assert hybrid_profile(history,rows[:12],today,"taproom") is None
    assert hybrid_profile(history[-20:],rows,today,"taproom") is None
    assert hybrid_profile([(d,v) for d,v in history if d.weekday()!=0],rows,today,"taproom") is None
    assert hybrid_profile([(d,0) for d,v in history],rows,today,"taproom") is None
    assert hybrid_candidate(history,rows,[],today,"taproom") is None
    assert hybrid_candidate(history,rows,history[:1],today,"taproom") is None
    assert hybrid_profile(history+[(today,999999)],rows,today,"taproom") == profile
    dates, values = zip(*history)
    model = select_model(values,dates,today,monthly_rows=rows,historical_channel="taproom")
    assert model["method"] == "historical_hybrid"
    assert model["month_weekday_profile_ml"] == profile
    assert model["daily_ml"] == profile[11][today.weekday()]
    assert select_model(values,dates,today,monthly_rows=rows)["method"] != "historical_hybrid"
    result = project_profile(1000,model,1,1,today)
    assert result["projection_method"] == "historical_hybrid"
    assert result["reorder_ml"] > 0
    assert project_profile(None,model,1,1,today)["status"] == "missing_count"
    flat = [(d,100) for d,v in history]
    dates, values = zip(*flat)
    assert select_model(values,dates,today,monthly_rows=rows,historical_channel="taproom")["method"] == "30"


def test_hybrid_integration_and_no_distribution_proxy(tmp_path):
    path = tmp_path/"db"
    initialize(path)
    today = date(2026,12,15)
    with connection(path) as db:
        for row in monthly():
            db.execute("""INSERT INTO monthly_sales
                (month,taproom_pints,distribution_kegs,distribution_cans,pint_ml,keg_ml,can_ml,imported_at)
                VALUES (:month,:taproom_pints,:distribution_kegs,:distribution_cans,:pint_ml,:keg_ml,:can_ml,'test')""",row)
        db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days) VALUES (1,'Test IPA',19558,0,21,7)")
        db.execute("INSERT INTO product_mappings VALUES ('pint',1,100,'draft')")
        for i,(day,volume) in enumerate(observed(today)):
            payload = {"receipt_type":"SALE","receipt_date":day.isoformat()+"T12:00:00Z","line_items":[{"variant_id":"pint","quantity":volume//100}]}
            db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)",(str(i),"now",json.dumps(payload)))
        now = datetime(2026,12,15,12,tzinfo=timezone.utc)
        def draft():
            return next(r for r in forecasts(db,now=now,tz=ZoneInfo("UTC"))["forecasts"] if r["stock_type"]=="draft")
        row = draft()
        assert row["forecast"]["method"] == "historical_hybrid"
        assert row["status"] == "missing_count"
        db.execute("INSERT INTO product_mappings VALUES ('keg',1,19558,'distribution')")
        payload = {"receipt_type":"SALE","receipt_date":"2026-12-01T12:00:00Z","line_items":[{"variant_id":"keg","quantity":1}]}
        db.execute("INSERT INTO pos_records VALUES ('receipts','distribution','now',?)",(json.dumps(payload),))
        assert draft()["forecast"]["method"] != "historical_hybrid"
