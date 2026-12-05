from datetime import datetime, timedelta, timezone
import json

from brewforecast.worker_health import evaluate, check, main
from brewforecast.worker_status import WorkerStatus, status_path

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def snapshot(age=0, active=None, failures=0, elapsed=0):
    return {"state":"running","heartbeat_at":(NOW-timedelta(seconds=age)).isoformat(),
            "active_job":active,"jobs":{"POS sync":{"last_started_at":
            (NOW-timedelta(seconds=elapsed)).isoformat(),"consecutive_failures":failures}}}


def test_policy():
    for data, reason in [
        ({"state":"stopped"},"worker_not_running"),
        (snapshot(age=181),"stale_heartbeat"),
        (snapshot(age=-61),"future_heartbeat"),
        (snapshot(active="POS sync",elapsed=3601),"job_timeout"),
        (snapshot(active="POS sync",elapsed=-61),"job_timeout"),
        (snapshot(active="POS sync",age=3601),"job_timeout"),
        (snapshot(failures=3),"repeated_job_failures"),
        (snapshot(active="unknown"),"invalid_worker_status"),
        ({"state":"running","heartbeat_at":"bad"},"invalid_worker_status"),
    ]:
        assert evaluate(data,now=NOW)=={"healthy":False,"reason":reason}
    assert evaluate(snapshot(age=180),now=NOW)["healthy"]
    assert evaluate(snapshot(age=1000,active="POS sync",elapsed=1000),now=NOW)["healthy"]
    assert evaluate(snapshot(failures=2),now=NOW)["healthy"]
    assert evaluate(snapshot(failures=2),now=NOW,failure_limit=2)["reason"]=="repeated_job_failures"


def test_cli(tmp_path,monkeypatch,capsys):
    database=tmp_path/"db"
    env={"BREWFORECAST_DB":str(database)}
    assert check(env)["reason"]=="worker_not_running"
    status=WorkerStatus(status_path(database))
    status.configure([])
    assert check(env)["healthy"]
    for values in ({"BREWFORECAST_HEARTBEAT_TIMEOUT":"bad"},
                   {"BREWFORECAST_HEARTBEAT_TIMEOUT":"89"},
                   {"BREWFORECAST_JOB_TIMEOUT":"179"},
                   {"BREWFORECAST_FAILURE_LIMIT":"0"}):
        assert check({**env,**values})["reason"]=="invalid_health_configuration"
    monkeypatch.setenv("BREWFORECAST_DB",str(database))
    assert main()==0
    assert json.loads(capsys.readouterr().out)["healthy"]
    status.stop()
    assert main()==1
    assert not json.loads(capsys.readouterr().out)["healthy"]
