from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection

AUTH=("admin","test")
HEADERS={"X-BrewForecast-Request":"1"}


def test_capacity_benchmark_expansion_constraints_and_isolation(tmp_path):
    path=tmp_path/"db"
    with TestClient(create_app(path,credentials=AUTH)) as client:
        def post(path,body):
            return client.post(path,auth=AUTH,headers=HEADERS,json=body)
        assert post("/api/beers",{"name":"IPA","can_enabled":False}).status_code==201
        url="/api/production/capacity-benchmark"
        slot={"beer_id":1,"earliest_brew_date":"2027-01-01","latest_ready_date":"2027-01-15",
              "fermentation_days":4,"conditioning_days":4,"draft_ml":300000,"can_ml":0}
        request={"slot":slot,"additions":[{"kind":"brite","capacity_ml":300000}]}
        assert client.post(url,json=request,headers=HEADERS).status_code==401
        assert client.post(url,json=request,auth=AUTH).status_code==403
        assert post(url,{**request,"brewing_weekdays":[7]}).status_code==422
        assert post(url,{**request,"outages":[{"equipment_id":999,"start":"2027-01-01","end":"2027-01-01"}]}).status_code==404
        report=post(url,request).json()
        base,expanded=report["baseline"],report["expanded"]
        assert report["read_only"]
        assert report["hypothetical_equipment"]==[{"id":-1,"kind":"brite","capacity_ml":300000}]
        assert base["theoretical_upper_batches"]==6
        assert base["theoretical_bottlenecks"]==["brite"]
        assert base["feasible_batches"]==4
        assert expanded["feasible_batches"]==5
        assert report["delta_feasible_ml"]==300000
        assert report["delta_theoretical_upper_ml"]==900000
        assert any(p["brite_id"]==-1 for p in expanded["proposals"])
        assert not expanded["search_capped"]
        assert post(url,{"slot":slot,"additions":[{"kind":"brite","capacity_ml":1}]}).json()["delta_feasible_ml"]==0
        blocked=post(url,{**request,"outages":[{"equipment_id":1,"start":"2027-01-01","end":"2027-01-15"}]}).json()
        assert blocked["baseline"]["feasible_batches"]==0
        assert blocked["baseline"]["limiting_result"]["equipment_kinds"]==["brewhouse"]
        assert post(url,{**request,"cleaning_days":2,"brewing_weekdays":[0]}).json()["baseline"]["feasible_batches"]<=base["feasible_batches"]
        with connection(path) as db:
            assert db.execute("SELECT count(*) FROM equipment").fetchone()[0]==8
            assert db.execute("SELECT count(*) FROM batches").fetchone()[0]==0
            assert db.execute("SELECT count(*) FROM stock_events").fetchone()[0]==0


def test_capacity_bound_search_cap(tmp_path):
    path=tmp_path/"db"
    with TestClient(create_app(path,credentials=AUTH)) as client:
        def post(path,body):
            return client.post(path,auth=AUTH,headers=HEADERS,json=body)
        assert post("/api/beers",{"name":"IPA","can_enabled":False}).status_code==201
        slot={"beer_id":1,"earliest_brew_date":"2027-01-01","latest_ready_date":"2028-01-01",
              "fermentation_days":1,"conditioning_days":1,"draft_ml":100,"can_ml":0}
        report=post("/api/production/capacity-benchmark",{"slot":slot}).json()["baseline"]
        assert report["feasible_batches"]==100
        assert report["search_capped"]
        assert report["limiting_result"]=={"status":"search_capped"}
        assert report["theoretical_upper_batches"]>=100
