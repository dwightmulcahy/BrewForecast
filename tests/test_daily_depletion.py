from datetime import date

import pytest

from brewforecast.forecast import project_daily


TODAY = date(2026, 12, 4)
PROFILE = [1000, 1000, 1000, 100, 100, 100, 100]


def test_busy_weekend_runs_out_earlier():
    result = project_daily(1500, PROFILE, 1, 1, TODAY)
    assert result["days_remaining"] == 1.5
    assert result["stockout_date"] == "2026-12-05"
    assert result["status"] == "brew_now"
    assert result["reorder_ml"] == 2000


def test_receipts_do_not_hide_earlier_stockout():
    late = [{"ready_date": "2026-12-06", "volume_ml": 3000}]
    assert project_daily(1500, PROFILE, 1, 1, TODAY, late)["days_remaining"] == 1.5
    timely = [{"ready_date": "2026-12-05", "volume_ml": 3000}]
    result = project_daily(1500, PROFILE, 1, 1, TODAY, timely)
    assert result["days_remaining"] == 8.1
    assert result["assumes_scheduled_receipts"]
    assert result["status"] == "scheduled"


def test_zero_days_and_unknown_stock():
    assert project_daily(None, PROFILE, 1, 1, TODAY)["status"] == "missing_count"
    assert project_daily(100, [0]*7, 1, 1, TODAY)["status"] == "no_observed_demand"
    assert project_daily(0, PROFILE, 1, 1, TODAY)["days_remaining"] == 0
    assert project_daily(50, [0, 0, 100, 0, 0, 0, 0], 1, 1, TODAY)["days_remaining"] == 2.5


def test_exact_depletion_and_overdue_receipt():
    overdue = [{"ready_date": "2026-12-03", "volume_ml": 10000}]
    assert project_daily(1000, PROFILE, 1, 1, TODAY, overdue)["days_remaining"] == 1
    assert project_daily(3400, PROFILE, 7, 1, TODAY)["days_remaining"] == 7
    assert project_daily(3400, PROFILE, 7, 1, TODAY)["reorder_ml"] == 4400


@pytest.mark.parametrize("stock", [1, 1000, 7000, 123456])
def test_uniform_profile_matches_constant_demand(stock):
    result = project_daily(stock, [100]*7, 2, 1, TODAY)
    assert result["days_remaining"] == round(stock / 100, 2)


def test_projection_horizon():
    result = project_daily(100000, [1]*7, 1, 1, TODAY)
    assert result["projection_capped"]
    assert result["days_remaining"] == 36500
