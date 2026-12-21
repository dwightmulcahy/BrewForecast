"""Run a read-only sync explicitly; scheduling is a separate integration."""
import os
import fcntl
from pathlib import Path
import logging
import time
from brewforecast.logging_config import configure_logging, event

from brewforecast.db import initialize
from brewforecast.secrets import read_secret
from brewforecast.loyverse import LoyverseClient, LoyverseError
from brewforecast.sync import synchronize


def main():
    database = os.environ.get("BREWFORECAST_DB", "data/brewforecast.sqlite3")
    token = read_secret(os.environ, "LOYVERSE_API_TOKEN")
    path = Path(database).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + '.pos-run.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        _run(database, token)


def _run(database, token):
    with LoyverseClient(token) as client:
        initialize(database)
        for resource in ("stores", "categories", "items", "receipts"):
            started = time.monotonic()
            try:
                count = synchronize(database, client, resource)
            except Exception as error:
                diagnostics = error.diagnostic_fields() if isinstance(error, LoyverseError) else {}
                event("sync_resource", logging.ERROR, resource=resource, outcome="failed",
                      error_type=type(error).__name__, duration_ms=round((time.monotonic()-started)*1000,2), **diagnostics)
                raise
            event("sync_resource", resource=resource, records=count, outcome="success",
                  duration_ms=round((time.monotonic()-started)*1000,2))


if __name__ == "__main__":
    configure_logging()
    try:
        main()
    except Exception:
        raise SystemExit(1) from None
