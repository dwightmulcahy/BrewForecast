from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.horizon_backtest import evaluate_horizons, exclude_receipt_gaps


def test_horizon_rolling_origins_and_missing_targets():
    start = date(2024, 1, 1)
    cutoff = start + timedelta(days=800)
    history = [(start + timedelta(days=i), 100) for i in range(800)]
    result = evaluate_horizons(history, cutoff)
    assert set(result) == {"7", "14", "30", "60", "90", "180"}
    for days, profile in result.items():
        assert profile["status"] == "available"
        assert profile["preferred_model"] == "recent_daily_rate"
        for window in profile["windows"]:
            assert window["actual_ml"] == 100 * int(days)
            assert window["predictions_ml"]["recent_daily_rate"] == window["actual_ml"]
            assert all(prediction == pytest.approx(window["actual_ml"])
                       for prediction in window["predictions_ml"].values())
        assert profile["models"]["recent_daily_rate"]["mae_ml"] == 0
    seven = result["7"]["windows"][-1]
    origin = date.fromisoformat(seven["origin"])
    changed = [(day, 900 if day >= origin else value) for day, value in history]
    changed.append((cutoff, 999999))
    compare = evaluate_horizons(changed, cutoff)["7"]["windows"][-1]
    assert compare["actual_ml"] == 6300
    assert compare["predictions_ml"] == seven["predictions_ml"]
    missing = [(day, value) for day, value in history if day != origin]
    assert evaluate_horizons(missing, cutoff)["7"]["evaluation_windows"] == result["7"]["evaluation_windows"] - 1


def test_zero_and_insufficient_demand():
    start = date(2026, 1, 1)
    history = [(start + timedelta(days=i), 0) for i in range(50)]
    result = evaluate_horizons(history, start + timedelta(days=50))
    assert result["7"]["models"]["recent_daily_rate"]["wape_pct"] is None
    assert result["180"]["status"] == "insufficient_history"
    assert result["180"]["models"] is None
    assert all(row["evaluation_windows"] == 0 for row in evaluate_horizons([], start).values())


def test_authenticated_diagnostics_endpoint(tmp_path):
    auth = ("admin", "test")
    with TestClient(create_app(tmp_path / "db", credentials=auth)) as client:
        endpoint = "/api/forecast/backtests"
        assert client.get(endpoint).status_code == 401
        assert client.post("/api/beers", auth=auth, headers={"X-BrewForecast-Request":"1"},
                           json={"name":"Test beer","can_enabled":False}).status_code == 201
        result = client.get(endpoint, auth=auth).json()
        assert result["scope"] == "physical_pool_daily_demand"
        assert result["validation"] == "non_overlapping_calendar_windows"
        assert result["forecasts"][0]["horizons"]["30"]["status"] == "insufficient_history"
        default = client.get("/api/forecasts", auth=auth).json()
        assert "horizon_backtests" not in default["forecasts"][0]


def test_long_receipt_free_periods_not_counted_as_zero():
    start = date(2026, 1, 1)
    days = [(start + timedelta(days=i), 0) for i in range(35)]
    diagnostics = {"receipt_free_gaps": [{"start":"2026-01-05","end":"2026-01-12","days":8}],
                   "last_receipt_day":"2026-01-25","trailing_receipt_free_days":10}
    kept = exclude_receipt_gaps(days, diagnostics, date(2026,2,5))
    assert [day.day for day, _ in kept] == list(range(1,5)) + list(range(13,26))
    diagnostics["trailing_receipt_free_days"] = 3
    assert len(exclude_receipt_gaps(days, diagnostics, date(2026,2,5))) == 27


def test_empirical_scenarios_thresholds_coverage_and_missing_stock():
    from brewforecast.horizon_backtest import empirical_uncertainty
    windows = [{"predictions_ml": {"recent_daily_rate": 700}, "actual_ml": 700 + error}
               for error in range(-500, 501, 100)]
    result = empirical_uncertainty(windows, [100] * 90, 7, 700)
    assert result["status"] == "qualified_empirical"
    assert result["scenarios"] == {"p10_ml": 300, "p50_ml": 700, "p90_ml": 1100}
    assert result["stock_pressure_pct"] == pytest.approx(600 / 11)
    assert result["coverage_windows"] == 1
    # The final +500 residual was not used to determine its own interval.
    assert result["observed_interval_coverage_pct"] == 0
    assert empirical_uncertainty(windows, [100] * 90, 7, None)["stock_pressure_pct"] is None
    assert empirical_uncertainty(windows, [100] * 13, 7, 700)["scenarios"] is None
    assert empirical_uncertainty(windows[:9], [100] * 90, 7, 700)["scenarios"] is None
    # Demand is clipped at zero. Empty stock plus zero demand isn't a shortage.
    zero = [{"predictions_ml": {"recent_daily_rate": 700}, "actual_ml": 0}] * 10
    clipped = empirical_uncertainty(zero, [1] * 90, 7, 0)
    assert clipped["scenarios"] == {"p10_ml": 0, "p50_ml": 0, "p90_ml": 0}
    assert clipped["stock_pressure_pct"] == 0
    assert empirical_uncertainty(windows, [100] * 90, 7, 99999)["stock_pressure_pct"] == 0
