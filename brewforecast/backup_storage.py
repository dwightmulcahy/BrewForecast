"""Check backup storage without modifying the live database."""
import os
from pathlib import Path
import tempfile


def validate_backup_storage(source, directory, env):
    if env.get("BREWFORECAST_REQUIRE_ISOLATED_BACKUP", "0") != "1":
        return
    source = Path(source).resolve()
    directory = Path(directory).resolve()
    if directory == source.parent or directory.is_relative_to(source.parent) or source.is_relative_to(directory):
        raise ValueError("Backup storage must be outside the live database directory")
    if not directory.is_dir() or not os.path.ismount(directory):
        raise ValueError("Backup storage must be a separate mounted directory")
    # Different mount paths need not be different physical storage devices.
    # Reject obvious aliasing of the same source directory.
    if os.path.samefile(source.parent, directory):
        raise ValueError("Backup mount aliases the live database directory")
    with tempfile.TemporaryFile(dir=directory) as probe:
        probe.write(b"brewforecast")
        probe.flush()
        os.fsync(probe.fileno())
