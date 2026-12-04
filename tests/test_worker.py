from unittest.mock import patch

import pytest

from brewforecast.worker import interval, run, main


class Stop:
    def __init__(self):
        self.done = False
    def is_set(self):
        return self.done
    def wait(self, seconds):
        self.done = True


def test_intervals():
    assert interval({}, "X", 900) == 900
    with pytest.raises(ValueError):
        interval({"X":"1"}, "X", 900)


def test_jobs_are_independent():
    called = []
    def bad():
        raise RuntimeError("secret")
    run(Stop(), {"LOYVERSE_API_TOKEN":"fake","BREWFORECAST_EMAIL_ENABLED":"1"},
        clock=lambda:0, sync_job=bad, email_job=lambda:called.append(1), backup_job=lambda env:None)
    assert called == [1]
    run(Stop(), {"BREWFORECAST_BACKUP_ENABLED":"0"}, clock=lambda:0)


def test_main(tmp_path, monkeypatch):
    monkeypatch.setenv("BREWFORECAST_DB", str(tmp_path/"db"))
    with patch("brewforecast.worker.run") as runner, patch("brewforecast.worker.signal.signal"):
        main()
        runner.assert_called_once()
    with patch("brewforecast.worker.fcntl.flock", side_effect=BlockingIOError):
        main()
