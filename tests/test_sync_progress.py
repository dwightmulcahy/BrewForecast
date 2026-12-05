import io
import json
from datetime import datetime, timezone

import httpx
import pytest

from brewforecast.db import initialize, connection
from brewforecast.logging_config import configure_logging
from brewforecast.loyverse import LoyverseClient, LoyverseError
from brewforecast.sync import synchronize


@pytest.fixture
def logs():
    stream = io.StringIO()
    configure_logging({"BREWFORECAST_LOG_LEVEL": "INFO"}, stream)
    yield stream
    configure_logging()


def events(stream):
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def test_progress_and_retry(tmp_path, logs):
    path = tmp_path / "db"
    initialize(path)
    now = datetime(2026, 12, 5, tzinfo=timezone.utc)
    row = {"receipt_number": "private receipt", "updated_at": "2026-12-04T00:00:00.000Z",
           "line_items": [], "customer_id": "private customer"}
    replies = iter([
        httpx.Response(429, headers={"Retry-After": "4"}),
        httpx.Response(200, json={"receipts": [row], "cursor": "private cursor"}),
        httpx.Response(200, json={"receipts": [{**row, "receipt_number": "second"}]}),
    ])
    with LoyverseClient("private token", transport=httpx.MockTransport(lambda _: next(replies)),
                        sleep=lambda _: None) as client:
        assert synchronize(path, client, "receipts", now=now) == 2
    entries = events(logs)
    progress = [e for e in entries if e["event"] == "sync_progress"]
    assert [e["outcome"] for e in progress] == ["started", "staged", "staged", "committing"]
    assert [e["records"] for e in progress] == [0, 1, 2, 2]
    assert [e["page"] for e in progress[1:3]] == [1, 2]
    assert all(e["mode"] == "initial" for e in progress)
    retry = next(e for e in entries if e["event"] == "sync_retry")
    assert retry["status"] == 429 and retry["attempt"] == 1 and retry["retry_seconds"] == 4
    assert "private" not in logs.getvalue()


def test_transport_retry_and_failed_staging(tmp_path, logs):
    path = tmp_path / "db"
    initialize(path)
    calls = 0
    def handler(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectError("private host", request=request)
        return httpx.Response(200, json={"receipts": [{}]})
    with LoyverseClient("private token", transport=httpx.MockTransport(handler), sleep=lambda _: None) as client:
        with pytest.raises(LoyverseError):
            synchronize(path, client, "receipts")
    entries = events(logs)
    assert any(e["event"] == "sync_retry" and e["error_reason"] == "transport_failure" for e in entries)
    assert not any(e.get("outcome") == "committing" for e in entries)
    assert "private" not in logs.getvalue()
    with connection(path) as db:
        assert not db.execute("SELECT * FROM sync_state").fetchall()
