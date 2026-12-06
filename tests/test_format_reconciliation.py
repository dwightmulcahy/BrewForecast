import json

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import connection

HEADERS = {"X-BrewForecast-Request": "1"}


def test_reconciliation_preserves_history_and_rejects_stale_preview(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        beer = client.post("/api/beers", json={"name": "Synthetic IPA"}, headers=HEADERS).json()
        identity = beer["id"]
        url = f"/api/beers/{identity}/reconciliation"
        with connection(path) as db:
            db.execute("INSERT INTO product_mappings VALUES (?,?,?,?)", ("synthetic", identity, 355, "can"))
            db.execute("""INSERT INTO stock_events
                (event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at)
                VALUES ('legacy',?,'draft','2026-01-01','count',19558,'legacy','2026-01-01')""", (identity,))
        preview = client.get(url).json()
        payload = {"replacement": {"name": "Synthetic IPA", "can_inventory_mode": "on_demand"},
                   "expected": preview["expected"], "draft_ml": 20000, "can_ml": 1,
                   "reason": "Verified physical inventory", "confirm_physical_counts": True}
        assert client.post(url, json=payload, headers=HEADERS).status_code == 422
        payload["can_ml"] = 0
        assert client.post(url, json=payload).status_code == 403
        assert client.post(url, json=payload, headers=HEADERS).status_code == 200
        assert client.post(url, json=payload, headers=HEADERS).status_code == 409
        assert client.get("/api/beers").json()[0]["can_inventory_mode"] == "on_demand"
        with connection(path) as db:
            rows = [dict(r) for r in db.execute("SELECT * FROM stock_events ORDER BY id")]
            assert len(rows) == 3 and rows[0]["event_key"] == "legacy"
            assert [r["volume_ml"] for r in rows] == [19558, 20000, 0]
            assert json.loads(rows[1]["note"])["before"]["can_inventory_mode"] == "separate"
            assert db.execute("SELECT COUNT(*) FROM product_mappings").fetchone()[0] == 1
        assert client.request("DELETE", f"/api/inventory/events/{rows[1]['id']}",
                             json={"expected_revision": 1}, headers=HEADERS).status_code == 403


def test_reconciliation_rejects_incompatible_mappings_and_batches(tmp_path):
    path = tmp_path / "db"
    with TestClient(create_app(path)) as client:
        identity = client.post("/api/beers", json={"name": "Synthetic lager"}, headers=HEADERS).json()["id"]
        url = f"/api/beers/{identity}/reconciliation"
        with connection(path) as db:
            db.execute("INSERT INTO product_mappings VALUES (?,?,?,?)", ("synthetic", identity, 473, "draft"))
        payload = {"replacement": {"name": "Synthetic lager", "draft_enabled": False},
                   "expected": client.get(url).json()["expected"], "draft_ml": 0, "can_ml": 0,
                   "reason": "Verified physical inventory", "confirm_physical_counts": True}
        assert client.post(url, json=payload, headers=HEADERS).status_code == 409
        with connection(path) as db:
            db.execute("DELETE FROM product_mappings")
            db.execute("""INSERT INTO batches
                (batch_key,beer_id,brew_date,transfer_date,ready_date,brewhouse_id,
                 fermenter_id,brite_id,draft_ml,can_ml,status)
                VALUES ('synthetic',?,'2026-01-01','2026-01-05','2026-01-10',
                        1,2,7,39000,0,'planned')""", (identity,))
        payload["expected"] = client.get(url).json()["expected"]
        assert client.post(url, json=payload, headers=HEADERS).status_code == 409
        assert client.get("/api/beers/999/reconciliation").status_code == 404
        with connection(path) as db:
            assert db.execute("SELECT COUNT(*) FROM stock_events").fetchone()[0] == 0
