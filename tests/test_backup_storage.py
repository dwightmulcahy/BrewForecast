from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from brewforecast.automatic_backup import run_backup
from brewforecast.backup import restore, verify
from brewforecast.backup_storage import validate_backup_storage
from brewforecast.db import connection, initialize
from brewforecast.preflight import preflight


def test_isolation_and_disposable_restore(tmp_path):
    data, snapshots, recovery = (tmp_path / name for name in ("data", "snapshots", "recovery"))
    for directory in (data, snapshots, recovery):
        directory.mkdir()
    source = data / "live.db"
    initialize(source)
    with connection(source) as db:
        db.execute("INSERT INTO beers(name,keg_ml,loss_bps,lead_days,safety_days) VALUES ('Synthetic',19558,400,21,7)")
        db.execute("""INSERT INTO stock_events
            (event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at)
            VALUES ('synthetic',1,'draft','2026-01-01','count',19558,'','2026-01-01')""")
    env = {"BREWFORECAST_DB": str(source), "BREWFORECAST_BACKUP_DIR": str(snapshots),
           "BREWFORECAST_REQUIRE_ISOLATED_BACKUP": "1", "BREWFORECAST_PASSWORD": "synthetic"}
    validate_backup_storage(source, data, {})
    for invalid in (data, data / "backups", tmp_path, tmp_path / "missing"):
        with pytest.raises(ValueError):
            validate_backup_storage(source, invalid, env)
    with pytest.raises(ValueError):
        run_backup(env)
    assert not list(snapshots.iterdir())
    with patch("brewforecast.backup_storage.os.path.ismount", return_value=True):
        with patch("brewforecast.backup_storage.os.path.samefile", return_value=True), pytest.raises(ValueError):
            validate_backup_storage(source, snapshots, env)
        with patch("brewforecast.backup_storage.tempfile.TemporaryFile", side_effect=PermissionError):
            with pytest.raises(PermissionError):
                run_backup(env)
        assert preflight(env)["checks"]["backup_isolation"]["status"] == "passed"
        target = run_backup(env, now=datetime(2026, 12, 6, tzinfo=timezone.utc))
    verify(target)
    destination = recovery / "restored.db"
    restore(target, destination)
    verify(destination)
    with connection(destination) as db:
        assert db.execute("SELECT name FROM beers").fetchone()[0] == "Synthetic"
        assert db.execute("SELECT volume_ml FROM stock_events").fetchone()[0] == 19558
        db.execute("UPDATE beers SET name='Restored only'")
    with connection(source) as db:
        assert db.execute("SELECT name FROM beers").fetchone()[0] == "Synthetic"
    with pytest.raises(FileExistsError):
        restore(target, destination)
    assert preflight(env)["checks"]["backup_isolation"]["status"] == "failed"
