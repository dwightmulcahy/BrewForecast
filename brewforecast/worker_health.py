"""Container health policy for the persistent worker status."""
from datetime import datetime, timezone
import json
import os

from brewforecast.worker_status import read_status


def evaluate(data, *, now=None, idle_seconds=180, job_seconds=3600, failure_limit=3):
    now = now or datetime.now(timezone.utc)
    if data.get("state") != "running":
        return {"healthy": False, "reason": "worker_not_running"}
    try:
        heartbeat = datetime.fromisoformat(data["heartbeat_at"])
        age = (now - heartbeat).total_seconds()
        jobs = data["jobs"]
        active = data["active_job"]
        if age < -60:
            return {"healthy": False, "reason": "future_heartbeat"}
        if active is not None:
            started = datetime.fromisoformat(jobs[active]["last_started_at"])
            elapsed = (now - started).total_seconds()
            if elapsed < -60 or elapsed > job_seconds or age > job_seconds:
                return {"healthy": False, "reason": "job_timeout"}
        elif age > idle_seconds:
            return {"healthy": False, "reason": "stale_heartbeat"}
        for job in jobs.values():
            if job["consecutive_failures"] >= failure_limit:
                return {"healthy": False, "reason": "repeated_job_failures"}
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
        return {"healthy": False, "reason": "invalid_worker_status"}
    return {"healthy": True, "reason": "ok"}


def check(env=None):
    env = os.environ if env is None else env
    try:
        idle = int(env.get("BREWFORECAST_HEARTBEAT_TIMEOUT", "180"))
        job = int(env.get("BREWFORECAST_JOB_TIMEOUT", "3600"))
        failures = int(env.get("BREWFORECAST_FAILURE_LIMIT", "3"))
        if not 90 <= idle <= 3600 or not idle <= job <= 86400 or not 1 <= failures <= 100:
            raise ValueError("Invalid worker health settings")
    except (TypeError, ValueError):
        return {"healthy": False, "reason": "invalid_health_configuration"}
    database = env.get("BREWFORECAST_DB", "data/brewforecast.sqlite3")
    return evaluate(read_status(database), idle_seconds=idle, job_seconds=job, failure_limit=failures)


def main():
    result = check()
    print(json.dumps(result))
    return 0 if result["healthy"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
