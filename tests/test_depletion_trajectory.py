from datetime import date
from brewforecast.forecast import depletion_trajectory


def test_trajectory():
    today = date(2026, 1, 31)
    model = {"daily_ml": 10}
    assert depletion_trajectory(None, model, today) == []
    assert depletion_trajectory(10, None, today) == []
    assert depletion_trajectory(0, model, today)[0]["stockout"]
    baseline = depletion_trajectory(25, model, today)
    assert [p["closing_ml"] for p in baseline] == [15, 5, 0]
    assert baseline[-1]["stockout"]
    arrivals = [{"ready_date": "2026-02-01", "volume_ml": 10}]
    conditional = depletion_trajectory(25, model, today, arrivals)
    assert [p["closing_ml"] for p in conditional] == [15, 15, 5, 0]
    assert conditional[1]["arrival_ml"] == 10
    assert len(depletion_trajectory(25, {"daily_ml": 0}, today)) == 180
    weekly = {"daily_ml": 10, "daily_profile_ml": [1, 2, 3, 4, 5, 6, 7]}
    assert [p["demand_ml"] for p in depletion_trajectory(100, weekly, today, horizon=2)] == [1, 2]
    monthly = {"daily_ml": 10, "monthly_profile_ml": list(range(1, 13))}
    assert [p["demand_ml"] for p in depletion_trajectory(100, monthly, today, horizon=2)] == [1, 2]
    combined = {"daily_ml": 10, "month_weekday_profile_ml": [[i]*7 for i in range(1, 13)]}
    assert [p["demand_ml"] for p in depletion_trajectory(100, combined, today, horizon=2)] == [1, 2]
