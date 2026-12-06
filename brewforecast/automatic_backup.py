"""Automatic backups in a dedicated directory; prune only managed snapshots."""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re

from brewforecast.backup import backup, verify
from brewforecast.backup_storage import validate_backup_storage
from brewforecast.logging_config import event

PATTERN = re.compile(r"auto-brewforecast-(\d{4}-\d{2}-\d{2})\.db")


def run_backup(env=None, *, now=None):
    env = os.environ if env is None else env
    now = now or datetime.now(timezone.utc)
    retention = int(env.get("BREWFORECAST_BACKUP_RETENTION_DAYS", "30"))
    if not 1 <= retention <= 3650:
        raise ValueError("Backup retention must be between 1 and 3650 days")
    source = Path(env.get("BREWFORECAST_DB", "data/brewforecast.sqlite3"))
    directory = Path(env.get("BREWFORECAST_BACKUP_DIR", str(source.parent / "backups")))
    validate_backup_storage(source, directory, env)
    today = now.astimezone(timezone.utc).date()
    target = directory / f"auto-brewforecast-{today.isoformat()}.db"
    if target.is_symlink():
        raise ValueError("Managed backup must not be a symlink")
    if target.exists():
        verify(target)
    else:
        backup(source, target)
        verify(target)
    # Do not prune anything until today's verified snapshot is available.
    cutoff = today - timedelta(days=retention - 1)
    removed = 0
    for candidate in directory.iterdir():
        match = PATTERN.fullmatch(candidate.name)
        if not match or candidate.is_symlink() or not candidate.is_file() or candidate == target:
            continue
        try:
            day = datetime.strptime(match.group(1), "%Y-%m-%d").date()
        except ValueError:
            continue
        if day < cutoff:
            candidate.unlink()
            removed += 1
    event("backup_result", outcome="verified", records=removed)
    return target
