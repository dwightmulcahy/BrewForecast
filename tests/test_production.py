from fastapi.testclient import TestClient

from brewforecast.api import create_app

HEADERS = {"X-BrewForecast-Request": "1"}


def test_production(tmp_path):
    with TestClient(create_app(tmp_path / "db")) as client:
        client.post("/api/beers", json={"name":"IPA"}, headers=HEADERS)
        assert len(client.get("/api/production/equipment").json()) == 8
        base = "/api/production"
        batch = {"batch_key":"first","beer_id":1,"brew_date":"2026-12-05",
                 "transfer_date":"2026-12-20","ready_date":"2026-12-25",
                 "brewhouse_id":1,"fermenter_id":2,"brite_id":7,
                 "draft_ml":600000,"can_ml":100000}
        def post(**changes):
            return client.post(base+"/batches", json={**batch,**changes}, headers=HEADERS)
        assert post(ready_date="2026-12-01").status_code == 422
        assert post(draft_ml=0,can_ml=0).status_code == 422
        assert post(beer_id=99).status_code == 404
        assert post(fermenter_id=7).status_code == 422
        assert post(draft_ml=900000).status_code == 422
        assert post().status_code == 201
        assert post().status_code == 201
        assert post(can_ml=1).status_code == 409
        assert post(batch_key="second").status_code == 409
        assert len(client.get(base+"/batches").json()) == 1
        assert client.get("/api/forecasts").json()["forecasts"][0]["scheduled_receipts"][0]["volume_ml"] == 600000
        assert client.put(base+"/equipment/99",json={"capacity_ml":800000},headers=HEADERS).status_code == 404
        assert client.put(base+"/equipment/2",json={"capacity_ml":800000,"active":False},headers=HEADERS).status_code == 409
        assert client.put(base+"/equipment/3",json={"capacity_ml":800000},headers=HEADERS).status_code == 200
        assert client.put(base+"/batches/99",json=batch,headers=HEADERS).status_code == 404
        assert client.put(base+"/batches/1",json={**batch,"ready_date":"2026-12-26"},headers=HEADERS).status_code == 200
        def status(value, ident=1):
            return client.post(f"{base}/batches/{ident}/status",json={"status":value},headers=HEADERS)
        def complete(draft=500000,can=100000,ident=1):
            return client.post(f"{base}/batches/{ident}/complete",json={"draft_ml":draft,"can_ml":can},headers=HEADERS)
        assert status("conditioning",99).status_code == 404
        assert status("conditioning").status_code == 409
        assert complete(ident=99).status_code == 404
        assert complete().status_code == 409
        assert status("brewing").status_code == 200
        assert status("brewing").status_code == 200
        assert client.put(base+"/batches/1",json=batch,headers=HEADERS).status_code == 409
        assert status("fermenting").status_code == 200
        assert status("conditioning").status_code == 200
        assert complete(draft=900000).status_code == 422
        assert complete().status_code == 200
        assert complete().status_code == 200
        assert complete(draft=1).status_code == 409
        assert status("cancelled").status_code == 409
        events = client.get("/api/inventory/events").json()
        assert len(events) == 2
        assert sum(e["volume_ml"] for e in events) == 600000
        assert not client.get("/api/forecasts").json()["forecasts"][0]["scheduled_receipts"]
        assert post(batch_key="second").status_code == 201
        assert status("cancelled",2).status_code == 200
