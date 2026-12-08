"""Regression coverage for final backend validation boundaries."""
from datetime import date

import httpx
import pytest

from brewforecast.db import connection, initialize
from brewforecast.inventory import apply_event_change
from brewforecast.loyverse import LoyverseClient, LoyverseError
from brewforecast.monthly_csv import CsvPreview, parse_monthly_csv
from brewforecast.preflight import preflight


def test_unknown_internal_inventory_action_is_rejected(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    with connection(path) as db:
        db.execute("INSERT INTO beers(id,name,keg_ml,loss_bps,lead_days,safety_days) VALUES (1,'IPA',19558,400,21,7)")
        db.execute("""INSERT INTO stock_events(event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at)
                   VALUES ('count',1,'draft','2026-01-01T00:00:00Z','count',1000,'fixture','2026-01-01T00:00:00Z')""")
        old = dict(db.execute("SELECT * FROM stock_events").fetchone())
        with pytest.raises(ValueError, match="Unsupported inventory event action"):
            apply_event_change(db, old, "unsupported")
        assert dict(db.execute("SELECT * FROM stock_events").fetchone()) == old


def test_transport_diagnostics_without_http_status():
    error = LoyverseError("private transport details", reason="transport_failure")
    assert error.diagnostic_fields() == {"error_reason": "transport_failure"}


@pytest.mark.parametrize("transport_error", [False, True])
def test_retry_limit_is_four_attempts_and_three_sleeps(transport_error):
    requests = []
    delays = []

    def handler(request):
        requests.append(request)
        if transport_error:
            raise httpx.ConnectError("private network details", request=request)
        return httpx.Response(503)

    with LoyverseClient("test", transport=httpx.MockTransport(handler), sleep=delays.append) as client:
        with pytest.raises(LoyverseError) as exc:
            list(client.pages("items"))
    assert len(requests) == 4
    assert delays == [1, 2, 4]
    assert exc.value.diagnostic_fields()["error_reason"] == (
        "transport_failure" if transport_error else "http_error")
    assert "private" not in str(exc.value)


@pytest.mark.parametrize("raw", [" ", "\ufeff", "Monthly Volumes & P&L\n\t "])
def test_missing_csv_header_has_stable_error(raw):
    payload = CsvPreview(text=raw, pint_ml=473, keg_ml=19558, old_can_ml=473,
                         new_can_ml=355, can_change_month=date(2026, 8, 1))
    with pytest.raises(ValueError, match="Missing CSV header"):
        parse_monthly_csv(payload)


def test_preflight_validates_explicit_runtime_identity(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    report = preflight({"BREWFORECAST_DB": str(path), "BREWFORECAST_PASSWORD": "test",
                        "BREWFORECAST_BACKUP_ENABLED": "0",
                        "BREWFORECAST_RUNTIME_IDENTITY": "0:0"})
    assert report["checks"]["runtime_identity"] == {"status": "failed", "error_type": "ValueError"}
    assert not report["local_checks_passed"]
