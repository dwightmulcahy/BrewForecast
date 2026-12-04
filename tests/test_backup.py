import sqlite3
import sys

import pytest

from brewforecast.backup import backup, restore, verify, main
from brewforecast.db import initialize, connection


def test_backup_restore(tmp_path):
    source = tmp_path / "db"
    snap = tmp_path / "backups" / "snapshot.db"
    target = tmp_path / "restored.db"
    initialize(source)
    with connection(source) as db:
        db.execute("INSERT INTO beers(name,keg_ml,loss_bps,lead_days,safety_days) VALUES ('IPA',19558,400,21,7)")
    backup(source,snap)
    verify(snap)
    restore(snap,target)
    with connection(target) as db:
        assert db.execute("SELECT name FROM beers").fetchone()[0] == "IPA"
    with pytest.raises(FileExistsError):
        backup(source,snap)
    with pytest.raises(FileExistsError):
        backup(source,source)
    with pytest.raises(FileExistsError):
        restore(snap,target)
    with pytest.raises(sqlite3.Error):
        backup(tmp_path/"missing",tmp_path/"failed")
    assert not (tmp_path/"failed").exists()
    empty = tmp_path/"empty"
    sqlite3.connect(empty).close()
    with pytest.raises(RuntimeError):
        verify(empty)


def test_cli(tmp_path, monkeypatch):
    source = tmp_path/"db"
    snap = tmp_path/"snap"
    target = tmp_path/"restored"
    initialize(source)
    for args in [
        ["backup",str(snap),"--database",str(source)],
        ["verify",str(snap)],
        ["restore",str(snap),"--database",str(target),"--offline-confirmed"],
    ]:
        monkeypatch.setattr(sys,"argv",["backup",*args])
        main()
    monkeypatch.setattr(sys,"argv",["backup","restore",str(snap),"--database",str(target)])
    with pytest.raises(SystemExit):
        main()
