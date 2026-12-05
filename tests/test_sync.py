from datetime import datetime, timezone
import json

import pytest

from brewforecast.db import connection, initialize
from brewforecast.loyverse import LoyverseError
from brewforecast.sync import synchronize, timestamp

NOW = datetime(2026, 12, 3, tzinfo=timezone.utc)


class Client:
    def __init__(self, pages):
        self.rows = pages

    def pages(self, resource, **filters):
        self.filters = filters
        yield from self.rows


def receipt(**changes):
    return dict(receipt_number="1", updated_at="2026-12-02T12:00:00Z",
                receipt_type="SALE", line_items=[{"variant_id": "v", "quantity": 2}],
                customer_id="private", note="private", **changes)


def test_initial_and_incremental(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    client = Client([[receipt()]])
    assert synchronize(path, client, "receipts", now=NOW) == 1
    assert "updated_at_min" not in client.filters
    changed = receipt()
    changed["cancelled_at"] = "2026-12-03T00:00:00Z"
    changed["updated_at"] = "2026-12-03T00:00:00Z"
    client = Client([[changed, receipt()]])
    synchronize(path, client, "receipts", now=NOW)
    assert "updated_at_min" in client.filters
    with connection(path) as db:
        rows = db.execute("SELECT payload FROM pos_records").fetchall()
        assert len(rows) == 1
        payload = json.loads(rows[0][0])
        assert payload["cancelled_at"]
        assert "customer_id" not in payload and "note" not in payload


def test_atomic_failure(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    with pytest.raises(LoyverseError):
        synchronize(path, Client([[receipt()], [{}]]), "receipts", now=NOW)
    with connection(path) as db:
        assert not db.execute("SELECT * FROM pos_records").fetchall()
        assert not db.execute("SELECT * FROM sync_state").fetchall()


def test_items(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    client = Client([[{"id": "item", "updated_at": "2026-12-02T12:00:00Z", "variants": [{"variant_id": "v", "sku": "IPA"}]}]])
    assert synchronize(path, client, "items", now=NOW) == 1
    assert client.filters["show_deleted"] == "true"
    with pytest.raises(ValueError):
        synchronize(path, client, "unknown", now=NOW)


@pytest.mark.parametrize("value", [None, "bad", "2026-12-01"])
def test_invalid_timestamp(value):
    with pytest.raises(LoyverseError):
        timestamp(value)


def test_invalid_lines_and_variants(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    row = receipt()
    row["line_items"] = None
    with pytest.raises(LoyverseError):
        synchronize(path, Client([[row]]), "receipts", now=NOW)
    with pytest.raises(LoyverseError):
        synchronize(path, Client([[{"id":"x", "updated_at":"2026-12-02T12:00:00Z", "variants":[1]}]]), "items", now=NOW)


def test_network_fetch_allows_concurrent_database_writes(tmp_path):
    path = tmp_path / "db"
    initialize(path)

    class WritingClient:
        def pages(self, resource, **filters):
            yield [receipt()]
            with connection(path) as db:
                db.execute("PRAGMA busy_timeout=100")
                db.execute("BEGIN IMMEDIATE")
                db.execute("INSERT INTO sync_state VALUES ('items','independent')")
                assert db.execute("SELECT count(*) FROM pos_records").fetchone()[0] == 0
            yield [receipt()]

    assert synchronize(path, WritingClient(), "receipts", now=NOW) == 2
    with connection(path) as db:
        assert db.execute("SELECT count(*) FROM pos_records").fetchone()[0] == 1
        assert db.execute("SELECT watermark FROM sync_state WHERE resource='items'").fetchone()[0] == "independent"


def test_sync_serializes_competing_callers(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    path = tmp_path / "db"
    initialize(path)
    entered, release, second_entered, second_started = Event(), Event(), Event(), Event()

    class First:
        def pages(self, resource, **filters):
            entered.set()
            assert release.wait(5)
            yield [receipt()]

    class Second:
        def pages(self, resource, **filters):
            second_entered.set()
            assert "updated_at_min" in filters
            yield [receipt()]

    def second_sync():
        second_started.set()
        return synchronize(path, Second(), "receipts", now=NOW)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(synchronize, path, First(), "receipts", now=NOW)
        try:
            assert entered.wait(5)
            second = pool.submit(second_sync)
            assert second_started.wait(5)
            assert not second_entered.wait(0.1)
        finally:
            release.set()
        assert first.result(timeout=5) == 1
        assert second.result(timeout=5) == 1


def test_failed_staging_releases_lock_and_cleans_up(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    with pytest.raises(LoyverseError):
        synchronize(path, Client([[receipt()], [{}]]), "receipts", now=NOW)
    assert synchronize(path, Client([[receipt()]]), "receipts", now=NOW) == 1
    assert all(p.name in {"db", "db-wal", "db-shm", "db.pos-sync.lock"} for p in tmp_path.iterdir())
