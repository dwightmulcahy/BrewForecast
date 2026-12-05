from datetime import datetime, timezone, timedelta

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.worker import run
from brewforecast.worker_status import WorkerStatus, read_status, status_path


class Stop:
    done = False

    def is_set(self):
        return self.done

    def wait(self, seconds):
        self.done = True


def test_status_lifecycle(tmp_path):
    database = tmp_path / "db"
    assert read_status(database)["state"] == "unavailable"
    now = datetime(2026,1,1,tzinfo=timezone.utc)
    status = WorkerStatus(status_path(database), now=lambda: now)
    assert read_status(database)["state"] == "starting"
    status.configure([("POS sync",900,None)])
    status.start("POS sync")
    assert read_status(database)["active_job"] == "POS sync"
    now += timedelta(seconds=3)
    status.finish("POS sync",3000,RuntimeError("secret token"))
    data=read_status(database)
    job=data["jobs"]["POS sync"]
    assert job["consecutive_failures"] == 1
    assert job["last_success_at"] is None
    assert job["last_error_type"] == "RuntimeError"
    assert "secret token" not in str(data)
    assert job["next_run_at"] == (now+timedelta(seconds=900)).isoformat()
    status.start("POS sync")
    status.finish("POS sync",10)
    job=read_status(database)["jobs"]["POS sync"]
    assert job["consecutive_failures"] == 0
    assert job["last_error_type"] is None
    assert job["last_success_at"] == now.isoformat()
    status.stop()
    assert read_status(database)["state"] == "stopped"
    for invalid in ("broken", "[]", '{"jobs":null}'):
        status_path(database).write_text(invalid)
        assert read_status(database)["state"] == "unavailable"


def test_worker_records_each_job(tmp_path):
    database=tmp_path/"db"
    status=WorkerStatus(status_path(database))
    def fail():
        raise ValueError("private")
    run(Stop(), {"LOYVERSE_API_TOKEN":"fake","BREWFORECAST_EMAIL_ENABLED":"1",
                 "BREWFORECAST_BACKUP_ENABLED":"0"}, clock=lambda:0, sync_job=fail,
        email_job=lambda:None,status=status)
    data=read_status(database)
    assert data["state"] == "running"
    assert data["active_job"] is None
    assert data["jobs"]["POS sync"]["consecutive_failures"] == 1
    assert data["jobs"]["Email alerts"]["last_success_at"]
    assert data["jobs"]["Email alerts"]["last_duration_ms"] == 0
    assert "Database backup" not in data["jobs"]


def test_authenticated_status(tmp_path):
    database=tmp_path/"db"
    auth=("admin","test")
    with TestClient(create_app(database, credentials=auth)) as client:
        assert client.get("/api/worker/status").status_code == 401
        assert client.get("/api/worker/status",auth=auth).json()["state"] == "unavailable"
        status=WorkerStatus(status_path(database))
        status.configure([])
        assert client.get("/api/worker/status",auth=auth).json()["state"] == "running"
