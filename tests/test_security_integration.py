import pytest
from fastapi.testclient import TestClient

from brewforecast.api import create_app


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "db", credentials=("admin","test-secret"))) as app:
        yield app


@pytest.mark.parametrize("path", [
    "/api/about", "/api/beers", "/api/pos/variants", "/api/pos/mapping-audit",
    "/api/inventory", "/api/inventory/events", "/api/forecasts",
    "/api/production/equipment", "/api/production/batches",
    "/api/history/monthly", "/api/history/monthly/seasonality",
    "/api/history/monthly/backtest", "/api/history/packaging",
    "/api/forecast/settings", "/api/worker/status", "/api/pos/history",
])
def test_reads_require_authentication(client,path):
    assert client.get(path).status_code == 401
    assert client.get(path,auth=("admin","wrong")).status_code == 401
    response = client.get(path,auth=("admin","test-secret"))
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]


@pytest.mark.parametrize("method,path", [
    ("POST","/api/beers"), ("PUT","/api/beers/1"),
    ("PUT","/api/pos/mappings/test"), ("POST","/api/pos/mappings/test/correct"),
    ("POST","/api/inventory/events"), ("PUT","/api/production/equipment/1"),
    ("POST","/api/production/batches"), ("PUT","/api/production/batches/1"),
    ("POST","/api/history/monthly/preview"), ("POST","/api/history/monthly/import"),
    ("PUT","/api/history/packaging"),
    ("POST","/api/production/batches/1/status"), ("POST","/api/production/batches/1/complete"),
])
def test_writes_require_auth_and_request_verification(client,method,path):
    auth = ("admin","test-secret")
    headers = {"X-BrewForecast-Request":"1"}
    assert client.request(method,path,json={},headers=headers).status_code == 401
    assert client.request(method,path,json={},auth=auth).status_code == 403
    assert client.request(method,path,json={},auth=auth,
                          headers={**headers,"Sec-Fetch-Site":"cross-site"}).status_code == 403
    assert client.request(method,path,json={},auth=auth,headers=headers).status_code == 422


def test_health_and_private_metadata(client):
    assert client.get("/health").json() == {"status":"ok"}
    for path in ("/docs","/redoc","/openapi.json"):
        assert client.get(path,auth=("admin","test-secret")).status_code == 404
    assert client.get("/api/beers",auth=("admin","test-secret")).json() == []


def test_forecast_settings_write_requires_auth_and_csrf(client):
    path = "/api/forecast/settings"
    auth = ("admin", "test-secret")
    headers = {"X-BrewForecast-Request": "1"}
    initial = client.get(path, auth=auth).json()
    payload = {"include_keg_distribution": not initial["include_keg_distribution"]}
    assert client.put(path, json=payload, headers=headers).status_code == 401
    assert client.put(path, json=payload, auth=auth).status_code == 403
    assert client.put(path, json=payload, auth=auth, headers={**headers, "Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get(path, auth=auth).json() == initial
    assert client.put(path, json=payload, auth=auth, headers=headers).status_code == 200
    assert client.get(path, auth=auth).json() == payload
