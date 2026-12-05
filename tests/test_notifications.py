from datetime import datetime, timezone
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from brewforecast.db import initialize, connection
from brewforecast.notifications import alert_lines, deliver, smtp_sender, main


def test_alerts():
    report = {"stale_sales": True, "unmapped_variants": ["v"], "invalid_receipt_count": 1,
              "forecasts": [{"name":"IPA","stock_type":"draft","status":"brew_now",
                             "provisional":True,"stockout_date":"2026-12-05","stock_ml":-1}]}
    lines = alert_lines(report)
    assert len(lines) == 5
    assert any("Provisional" in line for line in lines)
    assert any("negative inventory" in line for line in lines)


def test_delivery(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    now = datetime(2026,12,3,12,tzinfo=timezone.utc)
    messages = []
    def fail(lines):
        raise RuntimeError("mail failed")
    with pytest.raises(RuntimeError):
        deliver(path, fail, now=now)
    assert deliver(path, messages.append, now=now)
    assert not deliver(path, messages.append, now=now)
    assert len(messages) == 1
    with patch("brewforecast.notifications.forecasts", return_value={"stale_sales":False,"unmapped_variants":[],"invalid_receipt_count":0,"forecasts":[]}):
        assert not deliver(path, messages.append, now=now)


def test_smtp():
    env = {"SMTP_HOST":"mail.example","SMTP_FROM":"sender@example.test","SMTP_TO":"one@example.test,two@example.test",
           "SMTP_USERNAME":"user","SMTP_PASSWORD":"secret"}
    with patch("brewforecast.notifications.smtplib.SMTP") as factory:
        smtp = factory.return_value.__enter__.return_value
        smtp.send_message.return_value = {}
        smtp_sender(["Alert"], env)
        smtp.starttls.assert_called_once()
        smtp.login.assert_called_once_with("user","secret")
        smtp.send_message.assert_called_once()
        smtp.send_message.return_value = {"bad":"refused"}
        with pytest.raises(RuntimeError):
            smtp_sender(["Alert"], env)
    with patch("brewforecast.notifications.smtplib.SMTP_SSL") as factory:
        factory.return_value.__enter__.return_value.send_message.return_value = {}
        smtp_sender(["Alert"], {**env,"SMTP_TLS":"implicit"})
        factory.return_value.__enter__.return_value.starttls.assert_not_called()
    with pytest.raises(ValueError):
        smtp_sender(["Alert"], {**env,"SMTP_TLS":"none"})
    with pytest.raises(ValueError):
        smtp_sender(["Alert"], {**env,"SMTP_TO":""})


def test_cli(monkeypatch):
    monkeypatch.delenv("BREWFORECAST_EMAIL_ENABLED", raising=False)
    with patch("brewforecast.notifications.deliver") as send:
        main()
        send.assert_not_called()
        monkeypatch.setenv("BREWFORECAST_EMAIL_ENABLED","1")
        main()
        send.assert_called_once()


def test_smtp_does_not_block_database_writers(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    now = datetime(2026,12,3,12,tzinfo=timezone.utc)
    entered, release = Event(), Event()
    messages = []

    def sender(lines):
        messages.append(lines)
        entered.set()
        assert release.wait(5)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(deliver, path, sender, now=now)
        try:
            assert entered.wait(5)
            second = pool.submit(deliver, path, sender, now=now)
            with connection(path) as db:
                db.execute("PRAGMA busy_timeout=100")
                db.execute("BEGIN IMMEDIATE")
                db.execute("INSERT INTO sync_state VALUES ('items','test')")
        finally:
            release.set()
        assert first.result(timeout=5)
        assert not second.result(timeout=5)
    assert len(messages) == 1
