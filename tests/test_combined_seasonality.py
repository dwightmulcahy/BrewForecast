from datetime import date, datetime, timedelta, timezone
import json
from zoneinfo import ZoneInfo

from brewforecast.db import connection, initialize
from brewforecast.forecast import forecasts, select_model
from brewforecast.seasonal import combined_candidate, combined_profile, project_combined


def history_until(today):
    start = date(2024, 1, 1)
    history = []
    for i in range((today-start).days):
        day = start + timedelta(days=i)
        seasonal = 1000 if day.month in (12, 1, 2, 3) else 100
        history.append((day, seasonal * (3 if day.weekday() >= 5 else 1)))
    return history


def test_combined_selection_and_no_leakage():
    today = date(2026, 12, 15)
    history = history_until(today)
    profile = combined_profile(history, today)
    assert profile[11] == [1000]*5 + [3000]*2
    assert profile[6] == [100]*5 + [300]*2
    dates, values = zip(*history[-90:])
    model = select_model(values, dates, today, annual_history=history)
    assert model["method"] == "annual_weekday"
    assert model["backtest_mae_ml"] == 0
    assert model["month_weekday_profile_ml"] == profile
    assert model["daily_ml"] == 1000
    changed = [(d, 999999 if d >= today.replace(day=1) else v) for d,v in history]
    assert combined_profile(changed, today) == profile
    assert combined_profile(history[-90:], today) is None
    incomplete = [(d,v) for d,v in history if not (d.year == 2024 and d.month == 12 and d.weekday() == 6)]
    assert combined_profile(incomplete, today) is None
    assert combined_candidate(history, [(date(2025,12,1),1000)], today) is None


def test_combined_calendar_projection():
    today = date(2026,11,28)  # Saturday
    profile = [[100]*5+[300]*2 for _ in range(12)]
    profile[11] = [1000]*5+[3000]*2
    result = project_combined(1200, profile, 2, 2, today)
    assert result["days_remaining"] == 3.5
    assert result["reorder_ml"] == 1700
    assert result["stockout_date"] == "2026-12-01"
    assert result["status"] == "brew_now"
    timely = [{"ready_date":"2026-12-01","volume_ml":1000}]
    late = [{"ready_date":"2026-12-02","volume_ml":1000}]
    assert project_combined(1200, profile, 2, 2, today, timely)["days_remaining"] == 4.5
    assert project_combined(1200, profile, 2, 2, today, late)["days_remaining"] == 3.5
    assert project_combined(None, profile, 2, 2, today)["status"] == "missing_count"
    assert project_combined(100, [[0]*7 for _ in range(12)], 2, 2, today)["status"] == "no_observed_demand"


def test_combined_forecast_integration(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    today = date(2026,12,15)
    with connection(path) as db:
        db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days) VALUES (1,'IPA',19558,0,21,7)")
        db.execute("INSERT INTO product_mappings VALUES ('pint',1,100,'draft')")
        for i,(day,volume) in enumerate(history_until(today)):
            payload = {"receipt_type":"SALE","receipt_date":day.isoformat()+"T12:00:00Z","line_items":[{"variant_id":"pint","quantity":volume//100}]}
            db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)",(str(i),"now",json.dumps(payload)))
        db.execute("INSERT INTO stock_events(event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at) VALUES ('count',1,'draft','2026-12-15T00:00:00+00:00','count',50000,'test','2026-12-15T00:00:00+00:00')")
        result = forecasts(db,now=datetime(2026,12,15,12,tzinfo=timezone.utc),tz=ZoneInfo("UTC"))
        row = next(r for r in result["forecasts"] if r["stock_type"] == "draft")
        assert row["forecast"]["method"] == "annual_weekday"
        assert row["projection_method"] == "annual_weekday"
        assert row["with_scheduled_supply"]["projection_method"] == "annual_weekday"
