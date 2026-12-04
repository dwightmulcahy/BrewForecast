from unittest.mock import patch

from brewforecast.sync_cli import main


def test_main(monkeypatch, capsys):
    monkeypatch.setenv("LOYVERSE_API_TOKEN", "fake")
    monkeypatch.setenv("BREWFORECAST_DB", "fake.db")
    with patch("brewforecast.sync_cli.LoyverseClient") as client, patch("brewforecast.sync_cli.initialize") as init, patch("brewforecast.sync_cli.synchronize", return_value=3) as sync:
        main()
    client.assert_called_once_with("fake")
    init.assert_called_once_with("fake.db")
    assert sync.call_count == 4
    assert "receipts: 3" in capsys.readouterr().out
