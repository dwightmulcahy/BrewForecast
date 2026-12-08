"""Test conservative forecasting fallbacks and single-format production."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection, initialize
from brewforecast.forecast import eligible_days, forecasts, select_model

HEADERS = {"X-BrewForecast-Request": "1"}


def test_insufficient_seasonality_candidates_fall_back():
    today = date(2026, 12, 8)
    dates = [today - timedelta(days=i) for i in range(60, 0, -1)]
    values = [100] * len(dates)
    model = select_model(values, dates, today, annual_history=list(zip(dates, values)),
                         monthly_rows=[{"month": "2026-01-01", "taproom_pints": 100, "pint_ml": 473}],
                         historical_channel="taproom")
    assert model["method"] == "30"
    assert model["daily_ml"] == 100
    assert model["month_weekday_profile_ml"] is None
    assert model["monthly_profile_ml"] is None


def test_eligible_days_optional_dates_and_fresh_forecast(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    today = date(2026, 12, 8)
    start = today - timedelta(days=3)
    with connection(path) as db:
        db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days) VALUES (1,'IPA',19558,400,21,7)")
        assert eligible_days(db, 1, "draft", {start: 100}, start, today, ZoneInfo("UTC")) == ([100,0,0], 0)
        db.execute("INSERT INTO sync_state VALUES ('receipts','2026-12-08T10:00:00Z')")
        report = forecasts(db, now=datetime(2026,12,8,12,tzinfo=timezone.utc), tz=ZoneInfo("UTC"))
        assert not report["stale_sales"]
        assert report["forecasts"]
        assert all(not row["provisional"] for row in report["forecasts"])


def test_purchased_beer_and_nonoverlapping_single_format_batches(tmp_path):
    with TestClient(create_app(tmp_path / "db")) as client:
        def post(url, body):
            return client.post(url, json=body, headers=HEADERS)
        assert post("/api/beers", {"name": "House IPA", "can_enabled": False}).status_code == 201
        assert post("/api/beers", {"name": "Purchased Lager", "supply_type": "purchased"}).status_code == 201
        url = "/api/production/batches"
        batch = {"batch_key": "draft-only", "beer_id": 1, "brew_date": "2026-12-01",
                 "transfer_date": "2026-12-10", "ready_date": "2026-12-15",
                 "brewhouse_id": 1, "fermenter_id": 2, "brite_id": 7, "draft_ml": 200000, "can_ml": 0}
        assert post(url, {**batch, "beer_id": 2}).status_code == 422
        assert post(url, batch).status_code == 201
        later = {**batch, "batch_key": "later", "brew_date": "2026-12-20",
                 "transfer_date": "2026-12-25", "ready_date": "2026-12-30"}
        assert post(url, later).status_code == 201
        for status in ("brewing", "fermenting", "conditioning"):
            assert post(url + "/1/status", {"status": status}).status_code == 200
        assert post(url + "/1/complete", {"draft_ml": 190000, "can_ml": 0}).status_code == 200
        events = client.get("/api/inventory/events").json()
        assert len(events) == 1
        assert events[0]["stock_type"] == "draft"
        assert events[0]["volume_ml"] == 190000
