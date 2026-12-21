import json
from fastapi.testclient import TestClient
from brewforecast.api import create_app
from brewforecast.db import connection
from brewforecast.wholesale import PATH


def test_wholesale_snapshot(tmp_path, monkeypatch):
    database = tmp_path / "db"
    token = "integration-fixture-" * 3
    headers = {"Authorization": "Bearer " + token, "X-BrewForecast-Request": "1"}
    event = dict(
        event_id="q1", variant_id="v", quantity=2, package="sixtel", state="committed"
    )
    monkeypatch.delenv("BREWFORECAST_WHOLESALE_TOKEN", raising=False)
    with TestClient(create_app(database, credentials=("user", "password"))) as client:
        assert client.post(PATH, json={"events": []}, headers=headers).status_code == 401

    monkeypatch.setenv("BREWFORECAST_WHOLESALE_TOKEN", token)
    with TestClient(create_app(database, credentials=("user", "password"))) as client:

        def post(*events):
            return client.post(PATH, json={"events": list(events)}, headers=headers)
        assert client.post(PATH, auth=("user", "password")).status_code == 401
        assert client.get("/api/beers", headers=headers).status_code == 401
        assert (
            client.post(PATH, headers={"Authorization": "Bearer " + token}).status_code
            == 403
        )
        assert post(event).status_code == 422
        assert post(dict(event, customer="private")).status_code == 422
        assert post(event, dict(event, quantity=3)).status_code == 409
        with connection(database) as db:
            db.execute(
                "INSERT INTO beers(name,keg_ml,loss_bps,lead_days,safety_days) VALUES('IPA',19560,0,7,2)"
            )
            db.execute(
                "INSERT INTO product_mappings(variant_id,beer_id,serving_ml,channel) VALUES('v',1,19560,'distribution')"
            )
            for key, flag, lines in [
                ("r", False, [{"variant_id": "v"}]),
                ("c", True, []),
                ("other", False, []),
            ]:
                payload = dict(
                    receipt_type="SALE",
                    cancelled_at=flag,
                    line_items=lines,
                    receipt_date="2026-01-01T12:00:00Z",
                )
                db.execute(
                    "INSERT INTO pos_records VALUES('receipts',?,'now',?)",
                    (key, json.dumps(payload)),
                )
        result = post(event, event).json()
        assert len(result["capacity"]) == 8 and result["schedule"] == []
        assert len(result["demand"]) == 1
        assert result["demand"][0]["committed_ml"] == 39120
        for state in ("potential", "cancelled", "fulfilled"):
            assert (
                post(dict(event, state=state)).json()["demand"][0]["committed_ml"] == 0
            )
        for receipt in ("other", "c"):
            assert (
                post(dict(event, receipt=receipt)).json()["demand"][0]["committed_ml"]
                == 39120
            )
        matched = post(dict(event, receipt="r")).json()["demand"][0]
        assert (
            matched["pos_matched"]
            and matched["state"] == "fulfilled"
            and not matched["committed_ml"]
        )
        assert (
            post(dict(event, receipt="r", state="cancelled")).json()["demand"][0][
                "state"
            ]
            == "cancelled"
        )


def test_package_must_match_variant_channel(tmp_path, monkeypatch):
    database = tmp_path / "db"
    token = "integration-fixture-" * 3
    monkeypatch.setenv("BREWFORECAST_WHOLESALE_TOKEN", token)
    headers = {"Authorization": "Bearer " + token, "X-BrewForecast-Request": "1"}
    with TestClient(create_app(database, credentials=("user", "password"))) as client:
        with connection(database) as db:
            db.execute("INSERT INTO beers(name,keg_ml,loss_bps,lead_days,safety_days) VALUES('IPA',19558,0,7,2)")
            db.executemany("INSERT INTO product_mappings VALUES (?,1,?,?)",
                           [("d", 473, "draft"), ("c", 355, "can"), ("k", 19558, "distribution")])
        for variant, valid_package, serving in (("d", "draft", 473), ("c", "can", 355), ("k", "sixtel", 19558)):
            for package in ("draft", "can", "sixtel"):
                event = dict(event_id="quote", variant_id=variant, quantity=2,
                             package=package, state="committed")
                response = client.post(PATH, json={"events": [event]}, headers=headers)
                if package == valid_package:
                    assert response.status_code == 200
                    result = response.json()["demand"][0]
                    assert result["package"] == package
                    assert result["committed_ml"] == 2 * serving
                else:
                    assert response.status_code == 422
                    assert response.json()["detail"] == "Package does not match the POS variant channel"
        with connection(database) as db:
            assert db.execute("SELECT count(*) FROM stock_events").fetchone()[0] == 0
            assert db.execute("SELECT count(*) FROM pos_records").fetchone()[0] == 0
