import json

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection

HEADERS = {"X-BrewForecast-Request": "1"}


def test_catalog(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        assert client.get("/api/beers").json() == []
        assert client.post("/api/beers", json={"name": "IPA"}).status_code == 403
        assert client.post("/api/beers", json={"name": "IPA"}, headers={**HEADERS, "Sec-Fetch-Site": "cross-site"}).status_code == 403
        assert client.post("/api/beers", json={"name": " "}, headers=HEADERS).status_code == 422
        r = client.post("/api/beers", json={"name": "IPA"}, headers=HEADERS)
        assert r.status_code == 201
        beer = r.json()
        assert beer["keg_ml"] == 19558 and beer["loss_bps"] == 400
        assert client.post("/api/beers", json={"name": "IPA"}, headers=HEADERS).status_code == 409
        assert client.post("/api/beers", json={"name": "Stout"}, headers=HEADERS).status_code == 201
        assert client.put("/api/beers/999", json={"name": "Lager"}, headers=HEADERS).status_code == 404
        assert client.put("/api/beers/1", json={"name": "Stout"}, headers=HEADERS).status_code == 409
        assert client.put("/api/beers/1", json={"name": "IPA", "active": False}, headers=HEADERS).status_code == 200
        assert client.get("/api/beers").json()[0]["active"] == 0
        with connection(path) as db:
            db.execute("INSERT INTO pos_records VALUES (?, ?, ?, ?)", ("items", "i", "now", json.dumps({"item_name": "Pint", "variants": [{"variant_id": "v"}, {"id": "w"}, {}]})))
        assert len(client.get("/api/pos/variants").json()) == 2
        mapping = {"beer_id": 1, "serving_ml": 473, "channel": "draft"}
        def put(variant, data):
            return client.put(f"/api/pos/mappings/{variant}", json=data, headers=HEADERS)
        assert put("unknown", mapping).status_code == 404
        assert put("v", {"channel": "draft"}).status_code == 422
        assert put("v", {**mapping, "beer_id": 99}).status_code == 422
        assert put("v", mapping).status_code == 200
        assert put("v", mapping).status_code == 200
        assert put("v", {**mapping, "serving_ml": 500}).status_code == 409
        assert put("w", {**mapping, "channel": "ignored"}).status_code == 422
        assert put("w", {"channel": "ignored"}).status_code == 200
        assert client.get("/api/pos/variants").json()[0]["mapping"]["serving_ml"] == 473
