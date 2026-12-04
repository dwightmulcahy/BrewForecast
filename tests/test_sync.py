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
