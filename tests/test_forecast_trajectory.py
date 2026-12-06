from datetime import date

from brewforecast.forecast import depletion_trajectory


def test_extended_projection_horizon_and_arrivals():
    today = date(2026, 1, 1)
    model = {"daily_ml": 100}
    baseline = depletion_trajectory(50000, model, today)
    assert len(baseline) == 180
    assert baseline[-1]["closing_ml"] == 32000
    assert len(depletion_trajectory(50000, model, today, horizon=30)) == 30
    conditional = depletion_trajectory(50000, model, today, [
        {"ready_date": "2026-01-02", "volume_ml": 2000}])
    assert conditional[1]["arrival_ml"] == 2000
    assert conditional[1]["closing_ml"] == baseline[1]["closing_ml"] + 2000
    assert depletion_trajectory(None, model, today) == []
    assert depletion_trajectory(50000, None, today) == []
    assert len(depletion_trajectory(150, model, today)) == 2
