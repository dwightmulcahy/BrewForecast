from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from brewforecast.automatic_backup import run_backup
from brewforecast.backup import verify
from brewforecast.db import initialize
from brewforecast.worker import run

NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)


def test_retention_and_restart(tmp_path):
    source = tmp_path / "db"
    initialize(source)
    directory = tmp_path / "backups"
    directory.mkdir()
    env = {"BREWFORECAST_DB": str(source), "BREWFORECAST_BACKUP_RETENTION_DAYS": "2"}
    old = directory / "auto-brewforecast-2026-12-02.db"
    recent = directory / "auto-brewforecast-2026-12-03.db"
    manual = directory / "manual.db"
    invalid = directory / "auto-brewforecast-2026-99-99.db"
    for p in (old, recent, manual, invalid):
        p.write_bytes(b"keep or prune by name")
    link = directory / "auto-brewforecast-2026-01-01.db"
    link.symlink_to(manual)
    folder = directory / "auto-brewforecast-2026-01-02.db"
    folder.mkdir()
    target = run_backup(env, now=NOW)
    verify(target)
    assert not old.exists()
    assert all(p.exists() for p in (recent, manual, invalid, link, folder))
    before = target.stat().st_mtime_ns
    assert run_backup(env, now=NOW) == target
    assert target.stat().st_mtime_ns == before


def test_failure_preserves_backups(tmp_path):
    directory = tmp_path / "backups"
    directory.mkdir()
    old = directory / "auto-brewforecast-2026-01-01.db"
    old.write_bytes(b"previous snapshot")
    env = {"BREWFORECAST_DB": str(tmp_path / "missing"), "BREWFORECAST_BACKUP_DIR": str(directory)}
    with pytest.raises(Exception):
        run_backup(env, now=NOW)
    assert old.exists()
    target = directory / "auto-brewforecast-2026-12-04.db"
    target.write_bytes(b"corrupt")
    with pytest.raises(Exception):
        run_backup(env, now=NOW)
    assert old.exists()
    target.unlink()
    target.symlink_to(old)
    with pytest.raises(ValueError):
        run_backup(env, now=NOW)
    with pytest.raises(ValueError):
        run_backup({**env, "BREWFORECAST_BACKUP_RETENTION_DAYS": "0"}, now=NOW)


def test_worker_backup_switch():
    class Stop:
        done = False
        def is_set(self):
            return self.done
        def wait(self, seconds):
            self.done = True
    job = Mock()
    run(Stop(), {}, clock=lambda: 0, backup_job=job)
    job.assert_called_once_with({})
    job.reset_mock()
    run(Stop(), {"BREWFORECAST_BACKUP_ENABLED": "0"}, clock=lambda: 0, backup_job=job)
    job.assert_not_called()
