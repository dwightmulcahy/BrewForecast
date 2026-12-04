import pytest
from fastapi.testclient import TestClient

from brewforecast.api import create_app


def test_runtime_auth_and_static_files(tmp_path):
    public = tmp_path / "public"
    public.mkdir()
    (public / "index.html").write_text("<h1>BrewForecast</h1>")
    (public / "app.mjs").write_text("export {};")
    with TestClient(create_app(tmp_path / "db", public=public, credentials=("admin", "secret"))) as client:
        assert client.get("/health").json() == {"status": "ok"}
        for path in ("/", "/api/about", "/app.mjs"):
            response = client.get(path)
            assert response.status_code == 401
            assert response.headers["www-authenticate"].startswith("Basic")
        for header in ("invalid", "Bearer token", "Basic !!!", "Basic YQ=="):
            assert client.get("/", headers={"Authorization": header}).status_code == 401
        assert client.get("/", auth=("admin", "bad")).status_code == 401
        response = client.get("/", auth=("admin", "secret"))
        assert response.status_code == 200
        assert "BrewForecast" in response.text
        assert response.headers["cache-control"] == "no-store"
        assert client.get("/api/about", auth=("admin", "secret")).json()["started_at"]
        assert "javascript" in client.get("/app.mjs", auth=("admin", "secret")).headers["content-type"]
        assert client.get("/docs", auth=("admin", "secret")).status_code == 404


def test_required_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("BREWFORECAST_REQUIRE_AUTH", "1")
    monkeypatch.delenv("BREWFORECAST_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="credentials"):
        with TestClient(create_app(tmp_path / "db")):
            pass


def test_env_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("BREWFORECAST_REQUIRE_AUTH", "1")
    monkeypatch.setenv("BREWFORECAST_PASSWORD", "test-password")
    monkeypatch.setenv("BREWFORECAST_USERNAME", "operator")
    with TestClient(create_app(tmp_path / "db")) as client:
        assert client.get("/api/about", auth=("operator", "test-password")).status_code == 200
        assert client.get("/api/about").status_code == 401
