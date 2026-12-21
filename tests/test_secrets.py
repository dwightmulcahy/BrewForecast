import os
import stat
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from brewforecast.api import create_app
from brewforecast.db import initialize
from brewforecast.notifications import smtp_sender
from brewforecast.preflight import main as preflight_main, preflight
from brewforecast.secrets import MAX_SECRET_BYTES, read_secret
from brewforecast.sync_cli import main as sync_main
from brewforecast.wholesale import PATH, V2_PATH
from brewforecast.worker import run


def secret_file(tmp_path, name, value):
    path = tmp_path / name
    path.write_bytes(value)
    path.chmod(stat.S_IRUSR)
    return str(path)


def test_secret_file_does_not_change_legacy_environment(tmp_path):
    assert read_secret({}, "KEY", default="default") == "default"
    assert read_secret({"KEY": " legacy "}, "KEY") == " legacy "
    p = secret_file(tmp_path, "key", " pāss \r\n".encode())
    env = {"KEY": "", "KEY_FILE": p}
    assert read_secret(env, "KEY") == " pāss "
    assert env == {"KEY": "", "KEY_FILE": p}


@pytest.mark.parametrize("contents", [
    b"", b" \t", b"first\nsecond", b"secret\n\n", b"secret\x00", b"secret\x7f",
    b"broken\xff", b"x" * (MAX_SECRET_BYTES + 1), b"x",
])
def test_reject_malformed_secret_file(tmp_path, contents):
    p = secret_file(tmp_path, "fixture", contents)
    with pytest.raises(ValueError, match="KEY_FILE") as exc:
        read_secret({"KEY_FILE": p}, "KEY", min_file_length=2)
    assert p not in str(exc.value)
    assert exc.value.__cause__ is None


def test_reject_conflicting_missing_and_non_regular_secret(tmp_path):
    fifo = tmp_path / "named-pipe"
    os.mkfifo(fifo)
    for env in (
        {"KEY": "never-log-this", "KEY_FILE": str(fifo)},
        {"KEY_FILE": str(tmp_path / "missing")},
        {"KEY_FILE": ""},
        {"KEY_FILE": str(fifo)},
    ):
        with pytest.raises(ValueError) as exc:
            read_secret(env, "KEY")
        assert str(tmp_path) not in str(exc.value)
        assert "never-log-this" not in str(exc.value)


def test_app_startup_and_wholesale_with_separate_files(tmp_path, monkeypatch):
    user = secret_file(tmp_path, "username", b"cellar\n")
    password = secret_file(tmp_path, "password", b"literal%# test password")
    token = "synthetic-fixture-integration-token-only"
    wholesale = secret_file(tmp_path, "wholesale", token.encode())
    for key, path in {"BREWFORECAST_USERNAME": user, "BREWFORECAST_PASSWORD": password,
                      "BREWFORECAST_WHOLESALE_TOKEN": wholesale}.items():
        monkeypatch.delenv(key, raising=False)
        monkeypatch.setenv(key + "_FILE", path)
    monkeypatch.setenv("BREWFORECAST_REQUIRE_AUTH", "1")
    monkeypatch.setenv("LOYVERSE_API_TOKEN_FILE", str(tmp_path / "unmounted-worker-secret"))
    with TestClient(create_app(tmp_path / "db")) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/beers").status_code == 401
        assert client.get("/api/beers", auth=("cellar", "literal%# test password")).status_code == 200
        for endpoint, payload in [(PATH, {"events": []}), (V2_PATH, {"events": []})]:
            headers = {"Authorization": f"Bearer {token}", "X-BrewForecast-Request": "1"}
            assert client.post(endpoint, json=payload, headers=headers).status_code == 200
            assert client.get("/api/beers", headers=headers).status_code == 401
            assert client.post(endpoint, json=payload, auth=("cellar", "literal%# test password")).status_code == 401
        assert "BREWFORECAST_PASSWORD" not in os.environ
        assert "BREWFORECAST_WHOLESALE_TOKEN" not in os.environ
    monkeypatch.setenv("BREWFORECAST_PASSWORD", "legacy")
    with pytest.raises(ValueError, match="Configure only one"):
        with TestClient(create_app(tmp_path / "db")):
            pass


def test_worker_smtp_sync_cli_and_scoped_preflight(tmp_path, monkeypatch, capsys):
    db = tmp_path / "db"
    initialize(db)
    token = "synthetic-only"
    env = {
        "BREWFORECAST_DB": str(db), "BREWFORECAST_BACKUP_ENABLED": "0",
        "LOYVERSE_API_TOKEN_FILE": secret_file(tmp_path, "pos", token.encode()),
        "SMTP_USERNAME_FILE": secret_file(tmp_path, "smtp-user", b"mailer"),
        "SMTP_PASSWORD_FILE": secret_file(tmp_path, "smtp-password", b"test-password\n"),
        "SMTP_HOST": "smtp.example.test", "SMTP_FROM": "sender@example.test", "SMTP_TO": "receiver@example.test",
        "BREWFORECAST_EMAIL_ENABLED": "1",
    }
    for name in ("LOYVERSE_API_TOKEN", "SMTP_USERNAME", "SMTP_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("BREWFORECAST_PASSWORD_FILE", str(tmp_path / "unmounted-app-secret"))

    class Stop:
        stopped = False
        def is_set(self):
            return self.stopped
        def wait(self, _):
            self.stopped = True

    worker_jobs = []
    run(Stop(), env=env, sync_job=lambda: worker_jobs.append("pos"), email_job=lambda: worker_jobs.append("smtp"))
    assert worker_jobs == ["pos", "smtp"]
    with patch("brewforecast.sync_cli._run") as perform:
        sync_main()
        perform.assert_called_once_with(str(db), token)
    with patch("brewforecast.notifications.smtplib.SMTP") as factory:
        session = factory.return_value.__enter__.return_value
        session.send_message.return_value = {}
        smtp_sender(["Synthetic alert"], env)
        session.login.assert_called_once_with("mailer", "test-password")
    with patch("brewforecast.preflight.LoyverseClient") as pos, patch("brewforecast.preflight.smtplib.SMTP") as mail:
        client = pos.return_value.__enter__.return_value
        client.pages.side_effect = lambda _: (page for page in [[]])
        session = mail.return_value.__enter__.return_value
        session.noop.return_value = (250, b"ok")
        report = preflight(os.environ, network=True, role="worker")
        assert report["local_checks_passed"]
        pos.assert_called_once_with(token)
        session.login.assert_called_once_with("mailer", "test-password")
        session.send_message.assert_not_called()
    app_env = {"BREWFORECAST_DB": str(db), "BREWFORECAST_PASSWORD": "local",
               "LOYVERSE_API_TOKEN_FILE": str(tmp_path / "unmounted-pos"), "BREWFORECAST_EMAIL_ENABLED": "1"}
    app_report = preflight(app_env, role="app")
    assert app_report["local_checks_passed"] and "smtp" not in app_report["checks"]
    assert "loyverse" not in app_report["checks"]
    monkeypatch.setattr("sys.argv", ["preflight", "--role", "worker"])
    assert preflight_main() == 0
    assert token not in capsys.readouterr().out
    for name in ("LOYVERSE_API_TOKEN", "SMTP_USERNAME", "SMTP_PASSWORD"):
        assert name not in os.environ
