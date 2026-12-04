from datetime import date, datetime, timedelta, timezone
import json
from zoneinfo import ZoneInfo

from brewforecast.db import connection, initialize
from brewforecast.forecast import forecasts, select_model
from brewforecast.seasonal import monthly_profile, seasonal_candidate, project_monthly


def history_until(today, start=date(2024, 1, 1)):
    return [(start + timedelta(days=i), 1000 if (start + timedelta(days=i)).month in (12, 1, 2, 3) else 100)
            for i in range((today - start).days)]


def test_monthly_history_and_model_selection():
    today = date(2026, 12, 15)
    history = history_until(today)
    profile = monthly_profile(history, today)
    assert profile == [1000, 1000, 1000, 100, 100, 100, 100, 100, 100, 100, 100, 1000]
    recent = history[-90:]
    dates, values = zip(*recent)
    model = select_model(values, dates, today, annual_history=history)
    assert model["method"] == "annual_seasonal"
    assert model["backtest_mae_ml"] == 0
    assert model["monthly_profile_ml"] == profile
    assert model["daily_ml"] == 1000
    flat = [(d, 100) for d, _ in history]
    assert select_model([100] * 90, dates, today, annual_history=flat)["method"] == "30"


def test_incomplete_months_and_no_future_leakage():
    today = date(2026, 12, 15)
    history = history_until(today)
    assert monthly_profile(history, date(2025, 12, 15)) is None
    assert seasonal_candidate(history, [(date(2025, 12, 1), 1000)], today) is None
    assert seasonal_candidate(history[-90:], history[-28:], today) is None
    # Two prior years of December remain required, even with a huge partial month.
    changed = [(d, 999999 if d >= date(2026, 12, 1) else v) for d, v in history]
    assert monthly_profile(changed, today) == monthly_profile(history, today)
    missing = [(d, v) for d, v in history if not (d.year == 2024 and d.month == 12)]
    assert monthly_profile(missing, today) is None


def test_calendar_projection():
    today = date(2026, 11, 30)
    profile = [1000, 1000, 1000] + [100] * 8 + [1000]
    result = project_monthly(1500, profile, 1, 1, today)
    assert result["days_remaining"] == 2.4
    assert result["stockout_date"] == "2026-12-02"
    assert result["reorder_ml"] == 1100
    assert result["status"] == "scheduled"
    late = [{"ready_date": "2026-12-03", "volume_ml": 1000}]
    timely = [{"ready_date": "2026-12-01", "volume_ml": 1000}]
    assert project_monthly(1500, profile, 1, 1, today, late)["days_remaining"] == 2.4
    assert project_monthly(1500, profile, 1, 1, today, timely)["days_remaining"] == 3.4
    assert project_monthly(1500, profile, 1, 1, today, timely)["assumes_scheduled_receipts"]
    assert project_monthly(None, profile, 1, 1, today)["status"] == "missing_count"
    assert project_monthly(100, [0] * 12, 1, 1, today)["status"] == "no_observed_demand"
    assert project_monthly(0, profile, 1, 1, today)["status"] == "brew_now"
    assert project_monthly(100000, [1]*12, 1, 1, today)["projection_capped"]
    assert project_monthly(150, [100]*12, 1, 1, date(2028,2,28))["stockout_date"] == "2028-02-29"


def test_seasonal_forecast_integration(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    today = date(2026, 12, 15)
    with connection(path) as db:
        db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days) VALUES (1,'IPA',19558,0,21,7)")
        db.execute("INSERT INTO product_mappings VALUES ('pint',1,100,'draft')")
        for i, (day, volume) in enumerate(history_until(today)):
            payload = {"receipt_type":"SALE", "receipt_date":day.isoformat()+"T12:00:00Z",
                       "line_items":[{"variant_id":"pint","quantity":volume//100}]}
            db.execute("INSERT INTO pos_records VALUES ('receipts',?,?,?)",
                       (str(i), "now", json.dumps(payload)))
        db.execute("INSERT INTO stock_events(event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at) VALUES ('count',1,'draft','2026-12-15T00:00:00+00:00','count',50000,'test','2026-12-15T00:00:00+00:00')")
        now = datetime(2026,12,15,12,tzinfo=timezone.utc)
        row = next(r for r in forecasts(db, now=now, tz=ZoneInfo("UTC"))["forecasts"] if r["stock_type"] == "draft")
        assert row["forecast"]["method"] == "annual_seasonal"
        assert row["projection_method"] == "annual_seasonal"
        assert row["with_scheduled_supply"]["projection_method"] == "annual_seasonal"
