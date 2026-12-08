"""Test worker scheduling, external diagnostic failures and CLI exit contracts."""
from datetime import datetime, timezone
import json
import runpy
from unittest.mock import patch

import httpx
import pytest

from brewforecast.db import initialize, connection
from brewforecast.loyverse import response_error
from brewforecast.notifications import alert_lines, smtp_sender
from brewforecast.preflight import check_database
from brewforecast.worker import run
from brewforecast.pos_monthly_history import pos_monthly_observations


def test_nonurgent_and_confirmed_urgent_alerts():
    report = {"stale_sales": False, "unmapped_variants": [], "invalid_receipt_count": 0,
              "forecasts": [
                  {"name": "IPA", "stock_type": "draft", "status": "brew_now",
                   "provisional": False, "stockout_date": "2026-12-09", "stock_ml": 100},
                  {"name": "Lager", "stock_type": "can", "status": "scheduled", "stock_ml": 100},
                  {"name": "Stout", "stock_type": "draft", "status": "missing_count", "stock_ml": None}]}
    assert alert_lines(report) == ["IPA (draft): review brewing now; projected stockout 2026-12-09."]


def test_smtp_without_credentials():
    env = {"SMTP_HOST": "mail.example.test", "SMTP_FROM": "sender@example.test",
           "SMTP_TO": "recipient@example.test"}
    with patch("brewforecast.notifications.smtplib.SMTP") as factory:
        smtp = factory.return_value.__enter__.return_value
        smtp.send_message.return_value = {}
        smtp_sender(["Alert"], env)
        smtp.login.assert_not_called()
        smtp.starttls.assert_called_once()
        assert smtp.send_message.call_args.args[0]["To"] == "recipient@example.test"


def test_notification_entrypoint_disabled_and_failure(monkeypatch, tmp_path):
    monkeypatch.setenv("BREWFORECAST_EMAIL_ENABLED", "0")
    runpy.run_module("brewforecast.notifications", run_name="__main__")
    monkeypatch.setenv("BREWFORECAST_EMAIL_ENABLED", "1")
    monkeypatch.setenv("BREWFORECAST_DB", str(tmp_path / "missing" / "db"))
    with pytest.raises(SystemExit) as error:
        runpy.run_module("brewforecast.notifications", run_name="__main__")
    assert error.value.code == 1


def test_preflight_nonwritable_and_cli(monkeypatch, tmp_path, capsys):
    path = tmp_path / "db"
    initialize(path)
    with patch("brewforecast.preflight.os.access", return_value=False):
        with pytest.raises(PermissionError, match="not writable"):
            check_database(path)
    monkeypatch.setenv("BREWFORECAST_DB", str(path))
    monkeypatch.setenv("BREWFORECAST_PASSWORD", "test")
    monkeypatch.setenv("BREWFORECAST_BACKUP_ENABLED", "0")
    monkeypatch.setattr("sys.argv", ["preflight"])
    with pytest.raises(SystemExit) as error:
        runpy.run_module("brewforecast.preflight", run_name="__main__")
    assert error.value.code == 0
    assert json.loads(capsys.readouterr().out)["local_checks_passed"]


def test_untrusted_loyverse_error_without_codes():
    error = response_error(httpx.Response(400, json={"errors": []}))
    assert error.diagnostic_fields() == {"status": 400, "error_reason": "invalid_request"}


def test_worker_skips_not_due_and_stops_between_jobs():
    class Stop:
        done = False
        waits = 0

        def is_set(self):
            return self.done

        def wait(self, seconds):
            self.waits += 1
            if self.waits == 2:
                self.done = True

    stop = Stop()
    calls = []
    run(stop, {"LOYVERSE_API_TOKEN": "test", "BREWFORECAST_BACKUP_ENABLED": "0"},
        clock=lambda: 0, sync_job=lambda: calls.append("sync"))
    assert calls == ["sync"]
    assert stop.waits == 2
    stop = Stop()

    def halt():
        stop.done = True

    run(stop, {"LOYVERSE_API_TOKEN": "test", "BREWFORECAST_EMAIL_ENABLED": "1",
               "BREWFORECAST_BACKUP_ENABLED": "0"}, clock=lambda: 0,
        sync_job=halt, email_job=lambda: pytest.fail("job after stop"))
    assert stop.waits == 0


def test_worker_module_entrypoint_locked(monkeypatch, tmp_path):
    monkeypatch.setenv("BREWFORECAST_DB", str(tmp_path / "db"))
    with patch("fcntl.flock", side_effect=BlockingIOError):
        runpy.run_module("brewforecast.worker", run_name="__main__")


def test_current_month_verification_does_not_create_history(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    with connection(path) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(pos_month_verification)")}
        assert {"month", "fingerprint", "note", "verified_at"} <= columns
        db.execute("INSERT INTO pos_month_verification(month,fingerprint,note,verified_at) VALUES (?,?,?,?)",
                   ("2026-12-01", "a"*64, "synthetic evidence", "2026-12-08T00:00:00Z"))
        result = pos_monthly_observations(db, now=datetime(2026,12,8,12,tzinfo=timezone.utc))
        assert result["rows"] == []
