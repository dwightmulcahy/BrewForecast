"""Single-process periodic operations; no credentials in logs."""
import fcntl
import logging
import os
from pathlib import Path
import signal
from threading import Event
import time

from brewforecast.db import initialize
from brewforecast.runtime_identity import validate_runtime
from brewforecast.secrets import read_secret, smtp_credentials
from brewforecast.manual_sync import claim, finish, recover
from brewforecast.worker_status import WorkerStatus, status_path
from brewforecast.automatic_backup import run_backup
from brewforecast.sync_cli import main as sync
from brewforecast.notifications import main as notify

from brewforecast.logging_config import configure_logging, event


def interval(env, key, default):
    value = int(env.get(key, default))
    if not 60 <= value <= 86400:
        raise ValueError(f"{key} must be between 60 and 86400 seconds")
    return value


def run(stop, env=os.environ, clock=time.monotonic, sync_job=sync, email_job=notify, backup_job=run_backup, status=None, database=None):
    jobs = []
    if read_secret(env, "LOYVERSE_API_TOKEN"):
        jobs.append(("POS sync", interval(env,"BREWFORECAST_SYNC_SECONDS",900), sync_job))
    if env.get("BREWFORECAST_EMAIL_ENABLED") == "1":
        smtp_credentials(env)
        jobs.append(("Email alerts", interval(env,"BREWFORECAST_EMAIL_SECONDS",3600), email_job))
    if env.get("BREWFORECAST_BACKUP_ENABLED", "1") == "1":
        jobs.append(("Database backup", interval(env,"BREWFORECAST_BACKUP_SECONDS",86400), lambda: backup_job(env)))
    if status is not None:
        status.configure(jobs)
    due = [clock()] * len(jobs)
    while not stop.is_set():
        for i, (label, seconds, job) in enumerate(jobs):
            if stop.is_set():
                break
            manual = database is not None and label == 'POS sync' and claim(database)
            if manual or clock() >= due[i]:
                started = clock()
                if status is not None:
                    status.start(label)
                failure = None
                try:
                    job()
                    event("job_result", job=label, outcome="success", duration_ms=round((clock()-started)*1000,2))
                except Exception as error:
                    failure = error
                    event("job_result", logging.ERROR, job=label, outcome="failed", error_type=type(error).__name__, duration_ms=round((clock()-started)*1000,2))
                if status is not None:
                    status.finish(label, round((clock()-started)*1000,2), failure)
                if manual:
                    finish(database, failure is None)
                due[i] = clock() + seconds
        if not stop.is_set():
            if status is not None:
                status.publish()
            stop.wait(max(0.1, min(5 if database is not None else 60, min(due, default=clock()+60)-clock())))


def main():
    database = os.environ.get("BREWFORECAST_DB","data/brewforecast.sqlite3")
    validate_runtime(database)
    initialize(database)
    lock_path = Path(database).with_suffix(".worker.lock")
    with lock_path.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            event("worker_locked", logging.WARNING)
            return
        recover(database)
        configure_logging(source="worker", database=database)
        stop = Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
        event("worker_start")
        status = WorkerStatus(status_path(database))
        try:
            run(stop, status=status, database=database)
        finally:
            status.stop()
            event("worker_stop")


if __name__ == "__main__":
    main()
