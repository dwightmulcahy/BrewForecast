import json
import os
from fastapi.testclient import TestClient
from brewforecast.api import create_app
from brewforecast.log_api import read_tail, READ_BYTES


def record(**extra):
    return {"timestamp":"2026-01-01T00:00:00+00:00","level":"INFO",
            "event":"job_result","job":"POS sync","records":2,**extra}


def test_log_api(tmp_path):
    db = tmp_path / "db"
    logs = tmp_path / "logs"
    logs.mkdir()
    auth = ("admin","secret")
    (logs / "worker.jsonl").write_text("\n".join([
        json.dumps(record(level="ERROR", password="secret", route="secret", job="secret")),
        "{malformed", json.dumps(record()), json.dumps(record(records=3))])+"\n")
    (logs / "worker.jsonl.1").write_text(json.dumps(record(records=1))+"\n")
    with TestClient(create_app(db,credentials=auth)) as client:
        assert client.get("/api/logs/worker").status_code == 401
        assert client.get("/api/logs/unknown",auth=auth).status_code == 422
        assert client.get("/api/logs/worker?limit=201",auth=auth).status_code == 422
        assert client.get("/api/logs/worker?offset=-1",auth=auth).status_code == 422
        assert client.get("/api/logs/worker?level=bad",auth=auth).status_code == 422
        first = client.get("/api/logs/worker?limit=2",auth=auth).json()
        assert [x["records"] for x in first["records"]] == [3,2]
        assert first["next_offset"] == 2
        second = client.get("/api/logs/worker?offset=2&limit=2",auth=auth).json()
        assert second["malformed"] == 1
        assert len(second["records"]) == 2
        assert second["next_offset"] is None
        filtered = client.get("/api/logs/worker?level=ERROR",auth=auth)
        assert len(filtered.json()["records"]) == 1
        assert "secret" not in filtered.text
        assert client.get("/api/logs/app",auth=auth).json()["available"]
    with TestClient(create_app(db)) as client:
        assert client.get("/api/logs/worker").status_code == 403


def test_unsafe_and_bounded_reads(tmp_path):
    db = tmp_path / "db"
    assert not read_tail(db,"app")["available"]
    logs = tmp_path / "logs"
    logs.mkdir()
    secret = tmp_path / "secret"
    secret.write_text(json.dumps(record())+"\n")
    (logs / "app.jsonl").symlink_to(secret)
    os.link(secret, logs / "app.jsonl.1")
    os.mkfifo(logs / "app.jsonl.2")
    assert not read_tail(db,"app")["available"]
    (logs / "worker.jsonl").write_bytes(b"x" * READ_BYTES + b"\n"+json.dumps(record()).encode()+b"\n")
    result = read_tail(db,"worker")
    assert result["truncated"]
    assert len(result["records"]) == 1
    (logs / "worker.jsonl").write_text("\n".join([
        "[]",json.dumps(record(timestamp="bad")),json.dumps(record(timestamp="2026-01-01")),
        json.dumps(record(event="unknown")),json.dumps(record(records="secret")),
        json.dumps(record(records=10**20)), "x"*5000])+"\n")
    result = read_tail(db,"worker")
    assert result["malformed"] == 5
    assert all("records" not in r for r in result["records"])
