from unittest.mock import patch

from brewforecast.sync_cli import main


def test_main(monkeypatch):
    monkeypatch.setenv("LOYVERSE_API_TOKEN", "fake")
    monkeypatch.setenv("BREWFORECAST_DB", "fake.db")
    with patch("brewforecast.sync_cli.event") as log, patch("brewforecast.sync_cli.LoyverseClient") as client, patch("brewforecast.sync_cli.initialize") as init, patch("brewforecast.sync_cli.synchronize", return_value=3) as sync:
        main()
    client.assert_called_once_with("fake")
    init.assert_called_once_with("fake.db")
    assert sync.call_count == 4
    assert log.call_count == 4
    assert log.call_args.kwargs["resource"] == "receipts"
    assert log.call_args.kwargs["records"] == 3
