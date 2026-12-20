from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection

AUTH = ("admin", "test")
HEADERS = {"X-BrewForecast-Request": "1"}


def test_read_only_slot_preview(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path, credentials=AUTH)) as client:
        def post(url, data):
            return client.post(url, auth=AUTH, headers=HEADERS, json=data)
        assert post("/api/beers", {"name":"IPA","can_enabled":False}).status_code == 201
        assert post("/api/beers", {"name":"Purchased", "supply_type":"purchased"}).status_code == 201
        request = {"beer_id":1,"earliest_brew_date":"2026-12-01","latest_ready_date":"2026-12-10",
                   "fermentation_days":2,"conditioning_days":2,"draft_ml":300000,"can_ml":0}
        url = "/api/production/slot-preview"
        def preview(**changes):
            return post(url, {**request, **changes})
        assert client.post(url, json=request, headers=HEADERS).status_code == 401
        assert client.post(url, auth=AUTH, json=request).status_code == 403
        assert preview(beer_id=99).status_code == 404
        assert preview(beer_id=2).status_code == 422
        assert preview(draft_ml=0,can_ml=0).status_code == 422
        assert preview(can_ml=100).status_code == 422
        assert preview(latest_ready_date="2028-01-01").status_code == 422
        assert preview(latest_ready_date="2026-12-03").json()["reason"] == "production_lead_time_exceeds_window"
        assert preview(draft_ml=900000).json()["reason"] == "insufficient_active_capacity"
        initial = preview().json()["proposal"]
        assert initial["brew_date"] == "2026-12-01"
        assert initial["fermenter_id"] == 2
        assert post("/api/production/batches", {**initial,"batch_key":"first"}).status_code == 201
        # A single brewhouse is occupied on Dec 1; earliest alternative uses a
        # different fermenter and brite rather than conflicting with the first.
        next_slot = preview().json()
        assert next_slot["status"] == "feasible"
        assert next_slot["proposal"]["brew_date"] == "2026-12-02"
        assert next_slot["proposal"]["fermenter_id"] == 3
        assert next_slot["proposal"]["brite_id"] == 8
        impossible = preview(latest_ready_date="2026-12-05").json()
        assert impossible == {"status":"infeasible","reason":"existing_equipment_reservations",
                              "equipment_kinds":["brewhouse"]}
        with connection(path) as db:
            db.execute("UPDATE equipment SET active=0 WHERE kind='fermenter' AND id!=2")
        proposal = preview().json()["proposal"]
        assert proposal["brew_date"] == "2026-12-04"
        assert proposal["fermenter_id"] == 2
        with connection(path) as db:
            assert db.execute("SELECT count(*) FROM batches").fetchone()[0] == 1
            assert db.execute("SELECT count(*) FROM stock_events").fetchone()[0] == 0
