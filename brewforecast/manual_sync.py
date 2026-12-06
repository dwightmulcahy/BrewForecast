"""Single persistent manual POS request, consumed by the locked worker."""
from datetime import datetime, timedelta, timezone

from brewforecast.db import connection

THROTTLE_SECONDS = 300


def utc_now():
    return datetime.now(timezone.utc)


def read_request(database):
    with connection(database) as db:
        row = db.execute("SELECT * FROM manual_sync WHERE id=1").fetchone()
        return dict(row) if row else {"state": "idle"}


def enqueue(database, *, now=None):
    now = now or utc_now()
    with connection(database) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM manual_sync WHERE id=1").fetchone()
        if row:
            if row["state"] in ("queued", "running"):
                return dict(row), "duplicate"
            last = datetime.fromisoformat(row["finished_at"] or row["requested_at"])
            if now < last + timedelta(seconds=THROTTLE_SECONDS):
                return dict(row), "throttled"
        db.execute("""INSERT INTO manual_sync VALUES (1,'queued',?,NULL,NULL)
            ON CONFLICT(id) DO UPDATE SET state='queued',requested_at=excluded.requested_at,
            started_at=NULL,finished_at=NULL""", (now.isoformat(),))
        return dict(db.execute("SELECT * FROM manual_sync WHERE id=1").fetchone()), "queued"


def claim(database):
    with connection(database) as db:
        db.execute("BEGIN IMMEDIATE")
        cursor = db.execute("""UPDATE manual_sync SET state='running',started_at=?
            WHERE id=1 AND state='queued'""", (utc_now().isoformat(),))
        return bool(cursor.rowcount)


def finish(database, success):
    with connection(database) as db:
        db.execute("UPDATE manual_sync SET state=?,finished_at=? WHERE id=1 AND state='running'",
                   ("succeeded" if success else "failed", utc_now().isoformat()))


def recover(database):
    # Called only after acquiring the exclusive worker process lock.
    with connection(database) as db:
        db.execute("""UPDATE manual_sync SET state='interrupted',finished_at=?
            WHERE id=1 AND state='running'""", (utc_now().isoformat(),))
