from calendar import monthrange
from datetime import date

import pytest
from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.historical_backtest import evaluate_channel, metrics


def sample():
    return [dict(month=f"{year}-{month:02d}-01",
                 taproom_pints=monthrange(year,month)[1]*(6 if month <= 6 else 1),
                 distribution_kegs=0,distribution_cans=0,pint_ml=473,keg_ml=19558,can_ml=355)
            for year in (2022,2023,2024,2025) for month in range(1,13)]


def test_metrics():
    result = metrics([100,200],[80,240])
    assert result == pytest.approx({"observations":2,"mae_ml":30,"rmse_ml":(1000)**0.5,"mase":None,"bias_ml":10,"wape_pct":20})
    assert metrics([0,0],[10,20])["wape_pct"] is None
    assert metrics([100,200],[80,240],[10,40])["mase"] == 1.5
    assert metrics([100,200],[80,240],[10,0])["mase"] is None


def test_rolling_comparison():
    rows = sample()
    cutoff = date(2025,1,1)
    result = evaluate_channel(rows,cutoff,"taproom")
    assert result["status"] == "available"
    assert result["months"] == [f"2024-{m:02d}-01" for m in range(1,13)]
    assert result["preferred_model"] == "historical_seasonal"
    assert result["models"]["recent_daily_rate"]["observations"] == 12
    assert result["models"]["historical_seasonal"]["observations"] == 12
    assert evaluate_channel(rows[:36],cutoff,"taproom") == result
    assert evaluate_channel(rows, date(2024,3,1),"taproom")["status"] == "insufficient_history"
    assert evaluate_channel(rows,cutoff,"distribution_keg")["models"] is None
    assert evaluate_channel([],cutoff,"taproom")["months"] == []
    missing = [r for r in rows if r["month"] != "2024-02-01"]
    months = evaluate_channel(missing,cutoff,"taproom")["months"]
    assert months == ["2024-01-01"]+[f"2024-{m:02d}-01" for m in range(6,13)]


def test_api(tmp_path):
    auth=("admin","test")
    endpoint="/api/history/monthly/backtest"
    with TestClient(create_app(tmp_path/"db",credentials=auth)) as client:
        assert client.get(endpoint).status_code == 401
        assert client.get(endpoint+"?as_of=9999-01-01",auth=auth).status_code == 422
        assert client.post("/api/history/monthly/import",auth=auth,
            headers={"X-BrewForecast-Request":"1"},json={"rows":sample()}).status_code == 200
        result=client.get(endpoint+"?as_of=2025-01-01",auth=auth).json()
        assert result["scope"] == "aggregate_monthly_sales"
        assert result["validation"] == "rolling_one_month_ahead"
        assert result["profiles"]["taproom"]["preferred_model"] == "historical_seasonal"
        assert client.get(endpoint,auth=auth).status_code == 200


def test_aligned_series():
    result = evaluate_channel(sample(), date(2025,1,1), "taproom")
    points = result["series"]
    assert [p["month"] for p in points] == result["months"]
    assert all(p["month"] < "2025-01-01" for p in points)
    actual = [p["actual_ml"] for p in points]
    assert actual[0] == 31 * 6 * 473
    for model in ("recent_daily_rate", "historical_seasonal"):
        assert metrics(actual, [p[model + "_ml"] for p in points], [p["naive_scale_ml"] for p in points]) == result["models"][model]
    assert evaluate_channel([], date(2025,1,1), "taproom")["series"] == []


def test_partial_year_backtest_has_no_target_or_future_leakage():
    rows = sample()
    cutoff = date(2025, 1, 1)
    baseline = evaluate_channel(rows, cutoff, "taproom")
    for point in baseline["series"]:
        target = point["month"]
        target_row = next(r for r in rows if r["month"] == target)
        changed = [{**r, "taproom_pints": r["taproom_pints"] * 50}
                   if r["month"] >= target else r for r in rows]
        changed_result = evaluate_channel(changed, cutoff, "taproom")
        comparison = next(p for p in changed_result["series"] if p["month"] == target)
        assert comparison["actual_ml"] == target_row["taproom_pints"] * 473 * 50
        assert comparison["historical_seasonal_ml"] == point["historical_seasonal_ml"]
        assert comparison["recent_daily_rate_ml"] == point["recent_daily_rate_ml"]
        assert comparison["naive_scale_ml"] == point["naive_scale_ml"]


def test_mase_scale_ignores_gaps_and_handles_constant_history():
    rows = sample()
    for row in rows:
        row["taproom_pints"] = 100
    cutoff = date(2025, 1, 1)
    result = evaluate_channel(rows, cutoff, "taproom")
    assert result["status"] == "available"
    assert all(p["naive_scale_ml"] == 0 for p in result["series"])
    assert all(model["mase"] is None for model in result["models"].values())

    rows = sample()
    rows = [r for r in rows if r["month"] != "2022-03-01"]
    result = evaluate_channel(rows, cutoff, "taproom")
    for point in result["series"]:
        training = {date.fromisoformat(r["month"]): r["taproom_pints"] * r["pint_ml"]
                    for r in rows if r["month"] < point["month"]}
        pairs = []
        for month, value in training.items():
            previous = date(month.year - (month.month == 1), (month.month - 2) % 12 + 1, 1)
            if previous in training:
                pairs.append(abs(value - training[previous]))
        assert point["naive_scale_ml"] == pytest.approx(sum(pairs) / len(pairs))
