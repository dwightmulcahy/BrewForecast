from datetime import date, timedelta

from brewforecast.forecast import select_model, weekday_estimate, eligible_days
from brewforecast.db import initialize, connection


def test_weekday_model_wins_on_repeating_pattern():
    start = date(2026, 9, 7)
    dates = [start + timedelta(days=i) for i in range(84) if i not in (30, 42, 57)]
    values = [1000 if d.weekday() >= 4 else 100 for d in dates]
    today = start + timedelta(days=84)
    model = select_model(values, dates, today)
    assert model["method"] == "weekday"
    assert model["backtest_mae_ml"] == 0
    assert model["daily_profile_ml"] == [100, 100, 100, 100, 1000, 1000, 1000]
    assert model["daily_ml"] == 3400 / 7


def test_flat_demand_retains_simple_model_and_short_history_falls_back():
    start = date(2026, 9, 7)
    dates = [start + timedelta(days=i) for i in range(70)]
    model = select_model([200] * 70, dates, start + timedelta(days=70))
    assert model["method"] == "30"
    assert model["daily_profile_ml"] is None
    assert select_model([200] * 21, dates[:21], dates[21])["method"] == "30"
    assert weekday_estimate([(dates[0], 100), (dates[1], 300)], dates[7]) == 200


def test_eligible_days_retains_calendar_dates(tmp_path):
    from zoneinfo import ZoneInfo

    path = tmp_path / "db"
    initialize(path)
    start = date(2026, 10, 1)
    dates = []
    with connection(path) as db:
        values, excluded = eligible_days(db, 1, "draft", {start: 500},
                                         start, start + timedelta(days=3), ZoneInfo("UTC"), dates=dates)
        assert values == [500, 0, 0]
        assert dates == [start + timedelta(days=i) for i in range(3)]
        assert excluded == 0
