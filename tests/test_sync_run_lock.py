from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

from brewforecast.sync_cli import main


def test_full_run_serialization(tmp_path, monkeypatch):
    monkeypatch.setenv("BREWFORECAST_DB", str(tmp_path / "db"))
    entered, release, second_started = Event(), Event(), Event()
    calls = []

    def job(database, token):
        calls.append(database)
        if len(calls) == 1:
            entered.set()
            assert release.wait(5)

    def second():
        second_started.set()
        main()

    with patch("brewforecast.sync_cli._run", side_effect=job):
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(main)
            try:
                assert entered.wait(5)
                other = pool.submit(second)
                assert second_started.wait(5)
                # A nonblocking attempt on the same stable lock proves ownership.
                import fcntl
                import pytest
                with (tmp_path / "db.pos-run.lock").open("a") as lock:
                    with pytest.raises(BlockingIOError):
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                assert len(calls) == 1
            finally:
                release.set()
            first.result(timeout=5)
            other.result(timeout=5)
    assert len(calls) == 2
