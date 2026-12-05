from unittest.mock import patch

import pytest

from brewforecast.db import initialize, connection
from brewforecast.preflight import preflight, check_configuration, check_smtp, check_loyverse, main


def test_local_preflight(tmp_path):
    path = tmp_path / "db"
    initialize(path)
    env = {"BREWFORECAST_DB":str(path),"BREWFORECAST_PASSWORD":"secret","LOYVERSE_API_TOKEN":"private"}
    report = preflight(env)
    assert report["local_checks_passed"]
    assert report["checks"]["loyverse"]["status"] == "not_checked"
    assert report["checks"]["smtp"]["status"] == "disabled"
    assert not (tmp_path/"backups").exists()
    assert "secret" not in str(report) and "private" not in str(report)
    assert not preflight({**env,"BREWFORECAST_PASSWORD":""})["local_checks_passed"]
    assert not preflight({**env,"BREWFORECAST_DB":str(tmp_path/"missing")})["local_checks_passed"]
    assert not (tmp_path/"missing").exists()
    with connection(path) as db:
        db.execute("PRAGMA user_version=8")
    assert preflight(env)["checks"]["database"]["status"] == "failed"


@pytest.mark.parametrize("changes", [
    {"BREWFORECAST_BACKUP_ENABLED":"yes"},
    {"BREWFORECAST_BACKUP_SECONDS":"1"},
    {"BREWFORECAST_BACKUP_RETENTION_DAYS":"0"},
    {"LOYVERSE_API_TOKEN":"token","BREWFORECAST_SYNC_SECONDS":"1"},
    {"BREWFORECAST_EMAIL_ENABLED":"1"},
    {"SMTP_TO":", ,"},
    {"SMTP_TLS":"none"},
    {"SMTP_PORT":"0"},
    {"SMTP_USERNAME":"user"},
    {"BREWFORECAST_EMAIL_SECONDS":"1"},
])
def test_invalid_config(changes):
    env={"BREWFORECAST_PASSWORD":"password","BREWFORECAST_EMAIL_ENABLED":"1",
         "SMTP_HOST":"example.test","SMTP_FROM":"sender@example.test","SMTP_TO":"recipient@example.test"}
    if changes == {"BREWFORECAST_EMAIL_ENABLED":"1"}:
        env.pop("SMTP_HOST")
    with pytest.raises(ValueError):
        check_configuration({**env,**changes})


def test_network_probes(tmp_path):
    path=tmp_path/"db"
    initialize(path)
    env={"BREWFORECAST_DB":str(path),"BREWFORECAST_PASSWORD":"secret","LOYVERSE_API_TOKEN":"token",
         "BREWFORECAST_EMAIL_ENABLED":"1","SMTP_HOST":"mail.example.test","SMTP_FROM":"sender@example.test",
         "SMTP_TO":"recipient@example.test","SMTP_USERNAME":"user","SMTP_PASSWORD":"private"}
    with patch("brewforecast.preflight.LoyverseClient") as factory, patch("brewforecast.preflight.smtplib.SMTP") as smtp_factory:
        client=factory.return_value.__enter__.return_value
        client.pages.side_effect=lambda resource: iter_pages()
        smtp=smtp_factory.return_value.__enter__.return_value
        smtp.noop.return_value=(250,b"ok")
        report=preflight(env,network=True)
        assert report["local_checks_passed"]
        assert client.pages.call_count==4
        smtp.starttls.assert_called_once()
        smtp.login.assert_called_once()
        smtp.send_message.assert_not_called()
        smtp.noop.return_value=(500,b"private")
        assert preflight(env,network=True)["checks"]["smtp"]["status"]=="failed"
        assert "private" not in str(preflight(env,network=True))
    with patch("brewforecast.preflight.smtplib.SMTP_SSL") as factory:
        smtp=factory.return_value.__enter__.return_value
        smtp.noop.return_value=(250,b"ok")
        check_smtp({**env,"SMTP_TLS":"implicit","SMTP_USERNAME":"","SMTP_PASSWORD":""})
        smtp.starttls.assert_not_called()
        smtp.login.assert_not_called()
    with patch("brewforecast.preflight.LoyverseClient",side_effect=RuntimeError("private")):
        with pytest.raises(RuntimeError):
            check_loyverse(env)


def iter_pages():
    yield []


def test_cli(monkeypatch,tmp_path,capsys):
    import sys
    path=tmp_path/"db"
    initialize(path)
    monkeypatch.setenv("BREWFORECAST_DB",str(path))
    monkeypatch.setenv("BREWFORECAST_PASSWORD","secret")
    monkeypatch.setattr(sys,"argv",["preflight"])
    assert main()==0
    assert "secret" not in capsys.readouterr().out
    monkeypatch.delenv("BREWFORECAST_PASSWORD")
    assert main()==1
