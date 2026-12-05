from fastapi.testclient import TestClient
from brewforecast.api import create_app

AUTH = ("admin", "test-password")
HEADERS = {"X-BrewForecast-Request": "1"}
URL = "/api/history/packaging"
HISTORY = "/api/history/monthly"


def test_packaging_schedule(tmp_path):
    with TestClient(create_app(tmp_path/"db", credentials=AUTH)) as client:
        assert client.get(URL).status_code == 401
        defaults = client.get(URL, auth=AUTH).json()
        assert [row["can_ml"] for row in defaults] == [473,355]
        payload = dict(text="Year,Month,Taproom Pints,Distro Kegs,Distro Cans\n2026,Jul,1,2,3\n2026,Aug,1,2,3",
                       pint_ml=1,keg_ml=1,old_can_ml=1,new_can_ml=1,
                       can_change_month="2026-08-01",use_saved_packaging=True)
        def preview():
            return client.post(HISTORY+"/preview",auth=AUTH,headers=HEADERS,json=payload).json()
        result = preview()
        assert [r["can_ml"] for r in result["rows"]] == [473,355]
        assert client.post(HISTORY+"/import",auth=AUTH,headers=HEADERS,json=result["import_payload"]).status_code == 200
        updated = {**defaults[1],"can_ml":330}
        edit = {"setting":updated,"expected":defaults[1]}
        assert client.put(URL,auth=AUTH,json=edit).status_code == 403
        assert client.put(URL,auth=AUTH,headers=HEADERS,json=edit).status_code == 200
        assert client.put(URL,auth=AUTH,headers=HEADERS,json=edit).status_code == 409
        assert preview()["rows"][1]["status"] == "conflict"
        assert client.get(HISTORY,auth=AUTH).json()[1]["can_ml"] == 355
        new = {**updated,"effective_month":"2027-01-01"}
        assert client.put(URL,auth=AUTH,headers=HEADERS,json={"setting":new}).status_code == 200
        assert client.put(URL,auth=AUTH,headers=HEADERS,json={"setting":{**new,"effective_month":"2027-01-02"}}).status_code == 422
        assert client.put(URL,auth=AUTH,headers=HEADERS,json={"setting":{**new,"can_ml":0}}).status_code == 422
    with TestClient(create_app(tmp_path/"db",credentials=AUTH)) as client:
        assert len(client.get(URL,auth=AUTH).json()) == 3
