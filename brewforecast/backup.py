"""Online SQLite backup and explicitly offline restore."""
import argparse
import os
from pathlib import Path
import sqlite3
import tempfile

from brewforecast.db import SCHEMA_VERSION


def verify(path):
    with sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("Backup integrity check failed")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if not 1 <= version <= SCHEMA_VERSION:
            raise RuntimeError("Unsupported database schema")
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("Backup foreign key check failed")


def backup(source, destination):
    source, destination = Path(source), Path(destination)
    if source.resolve() == destination.resolve() or destination.exists():
        raise FileExistsError("Choose a new backup filename")
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".backup-", dir=destination.parent)
    os.close(fd)
    try:
        src = sqlite3.connect(source.resolve().as_uri()+"?mode=ro", uri=True)
        try:
            dest = sqlite3.connect(temporary)
            try:
                src.backup(dest)
            finally:
                dest.close()
        finally:
            src.close()
        verify(temporary)
        with open(temporary,"rb") as stream:
            os.fsync(stream.fileno())
        # Atomic publish without overwriting any existing backup.
        os.link(temporary,destination)
        directory = os.open(destination.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


def restore(source, destination):
    destination = Path(destination)
    if destination.exists() or any(Path(str(destination)+suffix).exists() for suffix in ("-wal","-shm")):
        raise FileExistsError("Stop all services and move existing database and sidecars aside before restoring")
    verify(source)
    backup(source,destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("backup","verify","restore"))
    parser.add_argument("file")
    parser.add_argument("--database",default=os.environ.get("BREWFORECAST_DB","data/brewforecast.sqlite3"))
    parser.add_argument("--offline-confirmed",action="store_true")
    args = parser.parse_args()
    if args.action == "backup":
        backup(args.database,args.file)
    elif args.action == "verify":
        verify(args.file)
    else:
        if not args.offline_confirmed:
            parser.error("Restore requires stopped services and --offline-confirmed")
        restore(args.file,args.database)


if __name__ == "__main__":
    main()
