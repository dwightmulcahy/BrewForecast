from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from brewforecast.api import create_app
from brewforecast.db import initialize
from brewforecast.manual_sync import claim, enqueue, finish, read_request, recover
from brewforecast.worker import run
from brewforecast.worker_status import WorkerStatus, status_path

HEADERS = {"X-BrewForecast-Request": "1"}


def test_queue_concurrency_and_recovery(tmp_path):
    db = tmp_path / "db"
    initialize(db)
    assert read_request(db)["state"] == "idle"
    with ThreadPoolExecutor(max_workers=4) as executor:
        outcomes = list(executor.map(lambda _: enqueue(db)[1], range(4)))
    assert outcomes.count("queued") == 1
    assert outcomes.count("duplicate") == 3
    initialize(db)
    assert claim(db)
    assert not claim(db)
    assert enqueue(db)[1] == "duplicate"
    recover(db)
    assert read_request(db)["state"] == "interrupted"
    assert enqueue(db)[1] == "throttled"
    assert enqueue(db, now=datetime.now(timezone.utc)+timedelta(minutes=6))[1] == "queued"
    assert claim(db)
    finish(db, False)
    assert read_request(db)["state"] == "failed"


def test_api_auth_and_worker_consumption(tmp_path):
    db = tmp_path / "db"
    url = "/api/pos/manual-sync"
    auth = ("ci", "synthetic-password")
    with TestClient(create_app(db, credentials=auth)) as client:
        assert client.get(url).status_code == 401
        assert client.post(url, auth=auth).status_code == 403
        assert client.post(url, auth=auth, headers=HEADERS).status_code == 503
        status = WorkerStatus(status_path(db))
        status.configure([("POS sync", 900, None)])
        assert client.post(url, auth=auth, headers={**HEADERS,"Sec-Fetch-Site":"cross-site"}).status_code == 403
        assert client.post(url, auth=auth, headers=HEADERS).json()["outcome"] == "queued"
        assert client.post(url, auth=auth, headers=HEADERS).json()["outcome"] == "duplicate"

        class Stop:
            done = False

            def is_set(self):
                return self.done

            def wait(self, seconds):
                self.done = True

        calls = []
        run(Stop(), {"LOYVERSE_API_TOKEN":"synthetic","BREWFORECAST_BACKUP_ENABLED":"0"},
            clock=lambda:0, sync_job=lambda:calls.append(1), database=db)
        assert calls == [1]
        assert client.get(url, auth=auth).json()["state"] == "succeeded"
        assert client.post(url, auth=auth, headers=HEADERS).status_code == 429


def test_unconfigured_auth_cannot_queue(tmp_path, monkeypatch):
    monkeypatch.delenv("BREWFORECAST_PASSWORD", raising=False)
    monkeypatch.delenv("BREWFORECAST_REQUIRE_AUTH", raising=False)
    with TestClient(create_app(tmp_path / "db")) as client:
        assert client.post("/api/pos/manual-sync", headers=HEADERS).status_code == 403


def test_stale_worker_rejected(tmp_path):
    db = tmp_path / "db"
    auth = ("ci", "synthetic-password")
    with TestClient(create_app(db, credentials=auth)) as client:
        status = WorkerStatus(status_path(db), now=lambda: datetime.now(timezone.utc)-timedelta(hours=25))
        status.configure([("POS sync", 900, None)])
        response = client.post("/api/pos/manual-sync", auth=auth, headers=HEADERS)
        assert response.status_code == 503
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert read_request(db)["state"] == "idle"
