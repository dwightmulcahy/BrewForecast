from datetime import date

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection
from brewforecast.safety_stock import PolicyPreview, preview

TODAY = date(2026, 12, 1)


def policy(**changes):
    return PolicyPreview(**{"beer_id":1,"stock_type":"draft","policy":"fixed",**changes})


def model(**changes):
    return {**{"daily_ml":100,"daily_profile_ml":None,"monthly_profile_ml":None,
               "month_weekday_profile_ml":None},**changes}


def row(**changes):
    return {**{"forecast":model(),"historical_demand":[{"volume_ml":v} for v in [80,120]*15],
               "stock_ml":1000,"supply_type":"house_brewed","provisional":False},**changes}


def test_fixed_and_days_policies_respect_calendar_and_stock():
    report = preview(row(), 7,TODAY,policy(fixed_ml=500,seasonal_multiplier=2))
    assert report["expected_lead_demand_ml"] == 700
    assert report["safety_stock_ml"] == 1000
    assert report["physical_stock_ml"] == 1000
    assert report["reorder_point_ml"] == 1700 and report["at_or_below_trigger"]
    weekly = row(forecast=model(daily_profile_ml=[100,200,300,400,500,600,700]))
    report = preview(weekly,2,TODAY,policy(policy="days",coverage_days=2))
    assert report["expected_lead_demand_ml"] == 300
    assert report["safety_stock_ml"] == 700
    assert report["reorder_point_ml"] == 1000
    monthly = row(forecast=model(monthly_profile_ml=[10]*11+[200]))
    assert preview(monthly,2,TODAY,policy())["expected_lead_demand_ml"] == 400
    combined = row(forecast=model(month_weekday_profile_ml=[[500]*7 for _ in range(12)]))
    assert preview(combined,2,TODAY,policy())["expected_lead_demand_ml"] == 1000
    assert preview(row(stock_ml=None),7,TODAY,policy())["status"] == "missing_count"
    assert preview(row(stock_ml=5000,supply_type="purchased"),7,TODAY,policy())["action"] == "order"
    assert preview(row(stock_ml=5000),7,TODAY,policy())["at_or_below_trigger"] is False


def test_variability_policy_qualified_and_monotone():
    assert preview(row(forecast=None),7,TODAY,policy())["status"] == "insufficient_history"
    assert preview(row(historical_demand=[]),7,TODAY,policy(policy="variability"))["status"] == "insufficient_variability_history"
    low = preview(row(),7,TODAY,policy(policy="variability",service_level=.8))
    high = preview(row(),7,TODAY,policy(policy="variability",service_level=.95))
    delayed = preview(row(),7,TODAY,policy(policy="variability",service_level=.95,lead_time_std_days=2))
    assert 0 < low["safety_stock_ml"] < high["safety_stock_ml"] < delayed["safety_stock_ml"]
    assert preview(row(),0,TODAY,policy(policy="variability",lead_time_std_days=2))["safety_stock_ml"] > 0


def test_authenticated_preview_does_not_mutate_pool(tmp_path):
    path = tmp_path / "db"
    auth = ("admin","test")
    headers = {"X-BrewForecast-Request":"1"}
    with TestClient(create_app(path, credentials=auth)) as client:
        url = "/api/forecast/safety-stock/preview"
        def post(**changes):
            return client.post(url,auth=auth,headers=headers,json={"beer_id":1,"stock_type":"draft","policy":"fixed",**changes})
        assert client.post(url,json={},headers=headers).status_code == 401
        assert post().status_code == 404
        assert client.post("/api/beers",auth=auth,headers=headers,json={"name":"IPA","can_enabled":False}).status_code == 201
        assert post().json()["status"] == "insufficient_history"
        assert client.post("/api/beers",auth=auth,headers=headers,json={"name":"Purchased","supply_type":"purchased"}).status_code == 201
        assert post(beer_id=2).json()["status"] == "insufficient_history"
        assert post(service_level=1).status_code == 422
        with connection(path) as db:
            assert db.execute("SELECT count(*) FROM stock_events").fetchone()[0] == 0
            assert db.execute("SELECT count(*) FROM batches").fetchone()[0] == 0
