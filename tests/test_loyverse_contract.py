from datetime import datetime, timezone
import json

import httpx
import pytest

from brewforecast.db import connection, initialize
from brewforecast.loyverse import LoyverseClient, LoyverseError
from brewforecast.sync import synchronize, api_timestamp

NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)


@pytest.mark.parametrize("resource", ["stores", "categories", "items", "receipts"])
def test_resource_parameters(tmp_path, resource):
    path = tmp_path / "db"
    initialize(path)
    requests = []

    def handler(request):
        requests.append(request)
        assert request.method == "GET"
        assert request.url.path == "/v1.0/" + resource
        params = request.url.params
        if resource == "categories":
            assert "updated_at_max" not in params
            assert "updated_at_min" not in params
        else:
            assert params["updated_at_max"] == "2026-12-04T00:00:00.000Z"
        if resource in {"items", "receipts", "categories"}:
            assert params["limit"] == "250"
        else:
            assert "limit" not in params
            assert "cursor" not in params
        if resource != "receipts":
            assert params["show_deleted"] == "true"
        else:
            assert "show_deleted" not in params
        return httpx.Response(200, json={resource: []})

    with LoyverseClient("test", transport=httpx.MockTransport(handler)) as client:
        synchronize(path, client, resource, now=NOW)
        synchronize(path, client, resource, now=NOW)
    assert "updated_at_min" not in requests[0].url.params
    if resource == "categories":
        assert "updated_at_min" not in requests[1].url.params
    else:
        assert requests[1].url.params["updated_at_min"] == "2026-12-03T23:55:00.000Z"


def test_unexpected_catalog_cursor():
    with LoyverseClient("test", transport=httpx.MockTransport(
        lambda _: httpx.Response(200, json={"stores": [], "cursor": "unexpected"})
    )) as client:
        with pytest.raises(LoyverseError, match="Unexpected cursor"):
            list(client.pages("stores"))


def test_out_of_window_and_interrupted_sync_preserve_existing_data(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    record = {"receipt_number": "R1", "receipt_type": "SALE",
              "updated_at": "2026-12-03T23:00:00Z", "line_items": []}
    response = {"receipts": [record]}
    with LoyverseClient("test", transport=httpx.MockTransport(
        lambda _: httpx.Response(200, json=response)
    )) as client:
        assert synchronize(path, client, "receipts", now=NOW) == 1
        response["receipts"] = [
            {**record, "cancelled_at": "2026-12-04T00:00:00Z", "updated_at": "2026-12-04T00:00:00Z"},
            {**record, "receipt_number": "R2", "updated_at": "2026-12-04T00:00:01Z"},
        ]
        with pytest.raises(LoyverseError, match="upper bound"):
            synchronize(path, client, "receipts", now=NOW)
    with connection(path) as db:
        rows = db.execute("SELECT payload FROM pos_records").fetchall()
        assert len(rows) == 1
        assert json.loads(rows[0][0])["cancelled_at"] is None
        assert db.execute("SELECT watermark FROM sync_state").fetchone()[0] == "2026-12-04T00:00:00.000000+00:00"


def test_wire_timestamp_and_watermark_precision(tmp_path):
    assert api_timestamp("2026-12-04T01:00:00.123999+01:00") == "2026-12-04T00:00:00.123Z"
    path = tmp_path / "db"
    initialize(path)
    now = datetime(2026,12,4,0,0,0,123999,tzinfo=timezone.utc)
    def handler(request):
        assert request.url.params["updated_at_max"] == "2026-12-04T00:00:00.123Z"
        return httpx.Response(200,json={"stores":[{"id":"test","updated_at":"2026-12-04T00:00:00.123Z"}]})
    with LoyverseClient("test",transport=httpx.MockTransport(handler)) as client:
        assert synchronize(path,client,"stores",now=now) == 1
    with connection(path) as db:
        assert db.execute("SELECT watermark FROM sync_state").fetchone()[0] == "2026-12-04T00:00:00.123000+00:00"


def test_categories_paginated_snapshot_and_rename(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    row = {"id":"c1","name":"Beer","created_at":"2026-08-13T19:48:09.000Z","deleted_at":None}
    def handler(request):
        assert "updated_at_min" not in request.url.params
        assert "updated_at_max" not in request.url.params
        assert request.url.params["show_deleted"] == "true"
        if request.url.params.get("cursor"):
            return httpx.Response(200,json={"categories":[{**row,"id":"c2","deleted_at":"2026-12-03T00:00:00.000Z"}]})
        return httpx.Response(200,json={"categories":[row],"cursor":"next"})
    with LoyverseClient("test",transport=httpx.MockTransport(handler)) as client:
        assert synchronize(path,client,"categories",now=NOW)==2
        row["name"]="Craft beer"
        assert synchronize(path,client,"categories",now=datetime(2026,12,5,tzinfo=timezone.utc))==2
        row["created_at"]="invalid"
        with pytest.raises(LoyverseError):
            synchronize(path,client,"categories",now=datetime(2026,12,6,tzinfo=timezone.utc))
    with connection(path) as db:
        rows={k:json.loads(v) for k,v in db.execute("SELECT record_id,payload FROM pos_records")}
        assert rows["c1"]["name"]=="Craft beer"
        assert rows["c2"]["deleted_at"]
        assert db.execute("SELECT watermark FROM sync_state").fetchone()[0]=="2026-12-05T00:00:00.000000+00:00"
