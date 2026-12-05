from fastapi.testclient import TestClient
import pytest

from brewforecast.api import create_app

AUTH = ("admin", "test-password")
HEADERS = {"X-BrewForecast-Request": "1"}
URL = "/api/history/monthly"
HEADER = "Year,Month,Taproom Pints,Distro Kegs (#),Distro Cans (#),Revenue ($)"


def request(text):
    return dict(text=text,pint_ml=473,keg_ml=19558,old_can_ml=473,new_can_ml=355,can_change_month="2026-08-01")


def test_preview_and_confirm(tmp_path):
    with TestClient(create_app(tmp_path/"db",credentials=AUTH)) as client:
        def preview(data):
            return client.post(URL+"/preview",auth=AUTH,headers=HEADERS,json=request(data))
        data = HEADER+'\n2026,Jul,"1,000",2,24,private\n2026,August,200,0,12,private\nTOTAL / AVG,,,,,\n'
        assert client.post(URL+"/preview",json=request(data)).status_code == 401
        assert client.post(URL+"/preview",auth=AUTH,json=request(data)).status_code == 403
        result = preview(data).json()
        assert result["importable"]
        assert [r["status"] for r in result["rows"]] == ["new","new"]
        assert [r["can_ml"] for r in result["rows"]] == [473,355]
        assert result["rows"][0]["taproom_ml"] == 473000
        assert "private" not in str(result)
        assert client.get(URL,auth=AUTH).json() == []
        assert client.post(URL+"/import",auth=AUTH,headers=HEADERS,json=result["import_payload"]).json()["inserted"] == 2
        assert [r["status"] for r in preview(data).json()["rows"]] == ["unchanged","unchanged"]
        conflict = preview(data.replace('"1,000"','999')).json()
        assert not conflict["importable"]
        assert conflict["rows"][0]["status"] == "conflict"
        assert client.post(URL+"/import",auth=AUTH,headers=HEADERS,json=conflict["import_payload"]).status_code == 409


def test_tsv_report_and_numeric_month(tmp_path):
    with TestClient(create_app(tmp_path/"db",credentials=AUTH)) as client:
        data = "\ufeffMonthly Volumes & P&L\nYear\tMonth\tTaproom Pints\tDistribution Kegs\tDistribution Cans\n2025\t1\t12\t0\t1\n\nTOTAL / AVG\t\t12\t0\t1"
        result = client.post(URL+"/preview",auth=AUTH,headers=HEADERS,json=request(data))
        assert result.status_code == 200
        assert result.json()["rows"][0]["month"] == "2025-01-01"


@pytest.mark.parametrize("data", [
    " ", "Monthly Volumes & P&L", "Year,Month", HEADER+"\n",
    HEADER+"\n2025,Jan,1,2,3\n2025,Jan,2,3,4",
    HEADER+"\n2025,Januwrong,1,2,3", HEADER+"\n2025,13,1,2,3",
    HEADER+"\n2025,Jan,-1,2,3", HEADER+"\n2025,Jan,1,2",
    HEADER+'\n2025,Jan,"broken', HEADER+"\n9999,Jan,1,2,3",
    HEADER+"\n2025,Jan,10000001,2,3",
    HEADER+"\n"+ "\n".join("2025,Jan,1,2,3" for _ in range(601)),
])
def test_invalid_preview(tmp_path,data):
    with TestClient(create_app(tmp_path/"db",credentials=AUTH)) as client:
        response = client.post(URL+"/preview",auth=AUTH,headers=HEADERS,json=request(data))
        assert response.status_code == 422


def test_transition_day_and_header_alias(tmp_path):
    with TestClient(create_app(tmp_path/"db",credentials=AUTH)) as client:
        payload = request("Year,Month,Taproom Pints,Distro Kegs Number,Distro Cans Number\n2025,Jan,1,2,3")
        assert client.post(URL+"/preview",auth=AUTH,headers=HEADERS,json=payload).status_code == 200
        payload["can_change_month"] = "2026-08-02"
        assert client.post(URL+"/preview",auth=AUTH,headers=HEADERS,json=payload).status_code == 422
