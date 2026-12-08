from calendar import monthrange
from datetime import date
from statistics import mean

import pytest
from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.historical_seasonality import seasonal_factors


def sample(years=(2022, 2023, 2024)):
    rows = []
    for year in years:
        for month in range(1, 13):
            days = monthrange(year, month)[1]
            growth = year - 2020
            rows.append(dict(month=f"{year}-{month:02d}-01",
                taproom_pints=days*growth*(3 if month <= 6 else 1),
                distribution_kegs=days*growth*(1 if month <= 6 else 3),
                distribution_cans=days*growth, pint_ml=473, keg_ml=19558, can_ml=355))
    return rows


def test_normalize_growth_month_length_and_channels():
    rows = sample()
    cutoff = date(2025, 1, 1)
    for channel, expected in (
        ("taproom",[1.5]*6+[.5]*6),
        ("distribution_keg",[.5]*6+[1.5]*6),
        ("distribution_can",[1]*12),
    ):
        profile = seasonal_factors(rows, cutoff, channel)
        assert profile["status"] == "available"
        assert profile["years"] == [2022,2023,2024]
        assert profile["factors"] == pytest.approx(expected)
        assert mean(profile["factors"]) == pytest.approx(1)


def test_requires_two_complete_anchor_years():
    rows = sample()
    rows = [r for r in rows if r["month"] != "2023-04-01"]
    profile = seasonal_factors(rows,date(2024,12,31),"taproom")
    assert profile["years"] == [2022]
    assert profile["factors"] is None
    assert profile["status"] == "insufficient_history"
    assert seasonal_factors([],date(2025,1,1),"taproom")["years"] == []


def test_median_resists_exceptional_year():
    rows = sample()
    for row in rows:
        if row["month"].startswith("2024-"):
            row["taproom_pints"] *= 100 if row["month"] == "2024-12-01" else 1
    result = seasonal_factors(rows,date(2025,1,1),"taproom")
    assert result["factors"] == pytest.approx([1.5]*6+[.5]*6)


def test_zero_and_nonrecurring_channel():
    rows = sample()
    for row in rows:
        row["distribution_cans"] = 0
        row["distribution_kegs"] = int(row["month"] in {"2022-01-01","2023-02-01","2024-03-01"})
    cutoff = date(2025,1,1)
    assert seasonal_factors(rows,cutoff,"distribution_can")["status"] == "insufficient_history"
    assert seasonal_factors(rows,cutoff,"distribution_keg")["status"] == "insufficient_recurring_demand"


def test_authenticated_api_and_cutoff(tmp_path):
    auth = ("admin","test")
    with TestClient(create_app(tmp_path/"db",credentials=auth)) as client:
        endpoint = "/api/history/monthly/seasonality"
        assert client.get(endpoint).status_code == 401
        assert client.get(endpoint+"?as_of=9999-01-01",auth=auth).status_code == 422
        response = client.post("/api/history/monthly/import",auth=auth,
            headers={"X-BrewForecast-Request":"1"},json={"rows":sample()})
        assert response.status_code == 200
        result = client.get(endpoint+"?as_of=2025-01-01",auth=auth).json()
        assert result["as_of"] == "2025-01-01"
        assert result["profiles"]["taproom"]["factors"] == pytest.approx([1.5]*6+[.5]*6)
        assert client.get(endpoint,auth=auth).status_code == 200


def test_partial_year_matched_month_normalization_and_cutoff():
    rows = sample((2022, 2023, 2024, 2025, 2026))
    cutoff = date(2025, 12, 8)
    result = seasonal_factors(rows, cutoff, "taproom")
    assert result["anchor_years"] == [2022, 2023, 2024]
    assert result["years"] == [2022, 2023, 2024, 2025]
    assert result["month_years"] == [[2022, 2023, 2024, 2025]] * 11 + [[2022, 2023, 2024]]
    assert result["factors"] == pytest.approx([1.5]*6+[.5]*6)
    assert seasonal_factors([r for r in rows if r["month"] < "2025-12-01"], cutoff, "taproom") == result
    assert seasonal_factors(rows, date(2026, 1, 1), "taproom")["anchor_years"] == [2022, 2023, 2024, 2025]


def test_partial_year_changes_shape_without_fabricating_missing_months():
    rows = sample((2023, 2024, 2025, 2026))
    for row in rows:
        if row["month"] in ("2025-02-01", "2026-02-01"):
            row["taproom_pints"] *= 2
    rows = [r for r in rows if r["month"] != "2026-04-01"]
    profile = seasonal_factors(rows, date(2026, 12, 8), "taproom")
    assert profile["month_years"][3] == [2023, 2024, 2025]
    assert profile["month_years"][11] == [2023, 2024, 2025]
    assert profile["month_years"][1] == [2023, 2024, 2025, 2026]
    assert profile["factors"][1] > profile["factors"][0]
    assert mean(profile["factors"]) == pytest.approx(1)
    assert seasonal_factors(rows, date(2026, 3, 1), "taproom")["years"] == [2023, 2024, 2025]


def test_partial_year_zero_sales_and_zero_reference():
    rows = sample((2023, 2024, 2025, 2026))
    for row in rows:
        if row["month"].startswith("2026-") or int(row["month"][5:7]) <= 3:
            row["taproom_pints"] = 0
    result = seasonal_factors(rows, date(2026, 12, 8), "taproom")
    assert result["years"] == [2023, 2024, 2025]
    for row in rows:
        if row["month"] == "2026-01-01":
            row["taproom_pints"] = 1000
    result = seasonal_factors(rows, date(2026, 4, 1), "taproom")
    assert result["years"] == [2023, 2024, 2025]
