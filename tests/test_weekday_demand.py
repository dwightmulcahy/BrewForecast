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


def test_deleted_and_restored_events_change_stockout_history(tmp_path):
    from zoneinfo import ZoneInfo

    path = tmp_path / "db"
    initialize(path)
    start = date(2026, 10, 1)
    today = start + timedelta(days=4)
    sales = {start: 100, start + timedelta(days=2): 200}
    with connection(path) as db:
        db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days) VALUES (1,'IPA',19558,400,21,7)")
        for key, at, kind, volume in (
            ("zero", "2026-09-30T12:00:00+00:00", "count", 0),
            ("pack", "2026-10-02T12:00:00+00:00", "packaged", 10000),
        ):
            db.execute("""INSERT INTO stock_events(event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at)
                VALUES (?,1,'draft',?,?,?,'test',?)""", (key, at, kind, volume, at))

        def history():
            dates = []
            values, excluded = eligible_days(db, 1, "draft", sales, start, today,
                                             ZoneInfo("UTC"), dates=dates)
            return values, excluded, dates

        expected = ([200, 0], 2, [start + timedelta(days=2), start + timedelta(days=3)])
        assert history() == expected
        db.execute("UPDATE stock_events SET deleted_at='2026-10-05T12:00:00+00:00' WHERE event_key='pack'")
        assert history() == ([], 4, [])
        db.execute("UPDATE stock_events SET deleted_at='2026-10-05T12:00:00+00:00' WHERE event_key='zero'")
        assert history() == ([100, 0, 200, 0], 0, [start + timedelta(days=i) for i in range(4)])
        db.execute("UPDATE stock_events SET deleted_at=NULL")
        assert history() == expected
