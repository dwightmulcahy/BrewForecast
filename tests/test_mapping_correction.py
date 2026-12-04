import json

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection

HEADERS = {"X-BrewForecast-Request":"1"}


def test_correction(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        client.post("/api/beers",json={"name":"IPA"},headers=HEADERS)
        with connection(path) as db:
            db.execute("INSERT INTO product_mappings VALUES ('pint',1,473,'draft')")
        old = {"beer_id":1,"serving_ml":473,"channel":"draft"}
        new = {**old,"serving_ml":500}
        payload = {"expected":old,"replacement":new,"reason":"Correct serving size","confirm_historical_recalculation":True}
        def correct(variant="pint", **changes):
            return client.post("/api/pos/mappings/"+variant+"/correct",json={**payload,**changes},headers=HEADERS)
        assert correct(confirm_historical_recalculation=False).status_code == 422
        assert correct("missing").status_code == 404
        assert correct(replacement=old).status_code == 200
        assert correct(replacement={**new,"beer_id":999}).status_code == 422
        assert correct().status_code == 200
        assert correct().status_code == 409
        audit = client.get("/api/pos/mapping-audit").json()
        assert len(audit) == 1
        assert json.loads(audit[0]["old_mapping"]) == old
        assert json.loads(audit[0]["new_mapping"]) == new
