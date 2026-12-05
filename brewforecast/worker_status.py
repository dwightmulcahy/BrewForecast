"""Privacy-safe worker state, separate from the SQLite sales database."""
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import tempfile


def status_path(database):
    return Path(database).with_suffix(".worker-status.json")


class WorkerStatus:
    def __init__(self, path, *, now=None):
        self.path = Path(path)
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.state = {"state": "starting", "jobs": {}, "started_at": self.now().isoformat(),
                      "active_job": None}
        self.publish()

    def publish(self):
        self.state["heartbeat_at"] = self.now().isoformat()
        fd, name = tempfile.mkstemp(prefix=".worker-status-", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w") as stream:
                json.dump(self.state, stream, allow_nan=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.path)
        finally:
            Path(name).unlink(missing_ok=True)

    def configure(self, jobs):
        self.state["state"] = "running"
        for label, seconds, _ in jobs:
            self.state["jobs"][label] = {"interval_seconds": seconds, "last_started_at": None,
                "last_finished_at": None, "last_success_at": None, "consecutive_failures": 0,
                "last_error_type": None, "last_duration_ms": None, "next_run_at": self.now().isoformat()}
        self.publish()

    def start(self, label):
        self.state["active_job"] = label
        self.state["jobs"][label]["last_started_at"] = self.now().isoformat()
        self.publish()

    def finish(self, label, duration_ms, error=None):
        now = self.now()
        job = self.state["jobs"][label]
        job["last_finished_at"] = now.isoformat()
        job["last_duration_ms"] = duration_ms
        job["next_run_at"] = (now + timedelta(seconds=job["interval_seconds"])).isoformat()
        if error is None:
            job["last_success_at"] = now.isoformat()
            job["consecutive_failures"] = 0
            job["last_error_type"] = None
        else:
            job["consecutive_failures"] += 1
            job["last_error_type"] = type(error).__name__
        self.state["active_job"] = None
        self.publish()

    def stop(self):
        self.state["state"] = "stopped"
        self.state["active_job"] = None
        self.publish()


def read_status(database):
    try:
        with status_path(database).open() as stream:
            data = json.load(stream)
        if not isinstance(data, dict) or not isinstance(data.get("jobs"), dict):
            return {"state": "unavailable", "jobs": {}}
        return data
    except (OSError, ValueError):
        return {"state": "unavailable", "jobs": {}}
