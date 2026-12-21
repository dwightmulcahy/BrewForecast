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


def test_rolling_plan_preview_priorities_outages_and_buffers(tmp_path):
    with TestClient(create_app(tmp_path / "db", credentials=AUTH)) as client:
        def post(url,data):
            return client.post(url, auth=AUTH, headers=HEADERS,json=data)
        assert post("/api/beers",{"name":"IPA","can_enabled":False}).status_code == 201
        url = "/api/production/plan-preview"
        first={"request_id":"first","priority":1,"beer_id":1,"earliest_brew_date":"2026-12-01",
               "latest_ready_date":"2026-12-09","fermentation_days":2,"conditioning_days":2,"draft_ml":300000,"can_ml":0}
        other={**first,"request_id":"second","priority":2}
        plan={"requests":[other,first],"cleaning_days":1,"outages":[{"equipment_id":2,"start":"2026-12-01","end":"2026-12-09"}]}
        assert client.post(url,json=plan,headers=HEADERS).status_code == 401
        assert client.post(url,json=plan,auth=AUTH).status_code == 403
        assert post(url,{**plan,"requests":[first,first]}).status_code == 422
        assert post(url,{**plan,"brewing_weekdays":[7]}).status_code == 422
        assert post(url,{**plan,"outages":[{"equipment_id":2,"start":"2026-12-02","end":"2026-12-01"}]}).status_code == 422
        assert post(url,{**plan,"outages":[{"equipment_id":999,"start":"2026-12-02","end":"2026-12-02"}]}).status_code == 404
        report=post(url,plan).json()
        assert report["read_only"] is True
        assert post(url,{**plan,"outages":plan["outages"]*2}).json()["existing_outage_conflicts"] == []
        assert [r["request_id"] for r in report["results"]]==["first","second"]
        a,b=[r["proposal"] for r in report["results"]]
        assert (a["brew_date"],b["brew_date"])==("2026-12-01","2026-12-03")
        assert a["fermenter_id"]!=2 and b["fermenter_id"]!=2
        assert post(url,{**plan,"requests":[{**first,"latest_ready_date":"2026-12-05"}],"brewing_weekdays":[0]}).json()["results"][0]["reason"] == "no_allowed_brewing_day"
        assert post(url,{**plan,"requests":[first,{**other,"latest_ready_date":"2026-12-05"}]}).json()["results"][1]["status"] == "infeasible"
        assert client.get("/api/production/batches",auth=AUTH).json() == []
        assert post("/api/production/batches",{**a,"batch_key":"existing"}).status_code == 201
        overlap={**plan,"outages":[{"equipment_id":a["fermenter_id"],"start":"2026-12-02","end":"2026-12-02"}]}
        assert post(url,overlap).json()["existing_outage_conflicts"] == [a["fermenter_id"]]
        assert len(client.get("/api/production/batches",auth=AUTH).json()) == 1
        with connection(tmp_path / "db") as db:
            assert db.execute("SELECT count(*) FROM stock_events").fetchone()[0]==0


def test_isolated_scenario_comparison(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path, credentials=AUTH)) as client:
        def post(url, data):
            return client.post(url, auth=AUTH, headers=HEADERS, json=data)
        assert post("/api/beers", {"name":"IPA","can_enabled":False}).status_code == 201
        item = {"request_id":"batch","priority":1,"beer_id":1,"earliest_brew_date":"2026-12-01",
                "latest_ready_date":"2026-12-05","fermentation_days":2,"conditioning_days":2,
                "draft_ml":300000,"can_ml":0}
        baseline = {"requests":[item]}
        outage = {"requests":[item], "outages":[{"equipment_id":1,"start":"2026-12-01","end":"2026-12-05"}]}
        increased = {"requests":[item,{**item,"request_id":"extra","latest_ready_date":"2026-12-12"}]}
        alternatives = [{"name":"Outage","plan":outage},{"name":"Growth","plan":increased}]
        payload = {"baseline":baseline,"alternatives":alternatives}
        url = "/api/production/scenario-comparison"
        assert client.post(url,json=payload,headers=HEADERS).status_code == 401
        assert client.post(url,json=payload,auth=AUTH).status_code == 403
        assert post(url,{**payload,"alternatives":[alternatives[0],{**alternatives[1],"name":" outage "}]}).status_code == 422
        assert post(url,{**payload,"alternatives":[{**alternatives[0],"name":"baseline"}]}).status_code == 422
        assert post(url,{**payload,"alternatives":[{**alternatives[0],"name":" "}]}).status_code == 422
        report = post(url,payload).json()
        assert report["read_only"]
        assert report["baseline"]["scheduled_ml"] == 300000
        blocked,growth = report["alternatives"]
        assert blocked["scheduled_ml"] == 0
        assert blocked["delta_scheduled_ml"] == -300000
        assert blocked["delta_unscheduled_ml"] == 300000
        assert blocked["bottleneck_request_counts"] == {"brewhouse":1}
        assert growth["delta_scheduled_ml"] == 300000
        assert growth["delta_unscheduled_ml"] == 0
        assert post(url,{**payload,"alternatives":alternatives[::-1]}).json()["alternatives"] == [growth,blocked]
        with connection(path) as db:
            assert db.execute("SELECT count(*) FROM batches").fetchone()[0] == 0
            assert db.execute("SELECT count(*) FROM stock_events").fetchone()[0] == 0
