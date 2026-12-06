"""Bounded reads from fixed operational log sources, never arbitrary paths."""
import json
import os
import stat
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from brewforecast.logging_config import EVENTS, LEVELS, log_directory

READ_BYTES = 512 * 1024
MAX_RECORD_BYTES = 4096
# Only numeric diagnostics and fixed categorical values cross the API boundary.
NUMERIC_FIELDS = {"status", "duration_ms", "records", "page", "page_records",
                  "attempt", "retry_seconds", "event_id", "beer_id", "batch_id",
                  "equipment_id", "draft_ml", "can_ml", "volume_ml", "schema_version"}
CATEGORIES = {
    "method": {"GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE", "OTHER"},
    "outcome": {"success", "failed", "sent", "suppressed", "verified"},
    "job": {"POS sync", "Email alerts", "Database backup"},
    "resource": {"receipts", "items", "variants"},
    "stock_type": {"draft", "can"},
}


def sanitize(raw):
    if not isinstance(raw, dict) or raw.get("level") not in LEVELS or raw.get("event") not in EVENTS | {"internal_log"}:
        return None
    try:
        stamp = datetime.fromisoformat(raw["timestamp"])
        if stamp.tzinfo is None:
            return None
    except (KeyError, TypeError, ValueError):
        return None
    result = {"timestamp": stamp.isoformat(), "level": raw["level"], "event": raw["event"]}
    for key in NUMERIC_FIELDS:
        value = raw.get(key)
        if type(value) in (int, float) and -1e18 <= value <= 1e18:
            result[key] = value
    for key, allowed in CATEGORIES.items():
        value = raw.get(key)
        if isinstance(value, str) and value in allowed:
            result[key] = value
    return result


def read_tail(database, source, level=None, offset=0, limit=100):
    directory = log_directory(database)
    records = []
    malformed = 0
    available = False
    truncated = False
    try:
        dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        return {"records": [], "available": False, "malformed": 0, "truncated": False, "next_offset": None}
    try:
        for suffix in ("", *("." + str(i) for i in range(1, 11))):
            try:
                fd = os.open(source + ".jsonl" + suffix, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
            except OSError:
                continue
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    continue
                available = True
                start = max(0, info.st_size - READ_BYTES)
                stream.seek(start)
                chunk = stream.read(READ_BYTES)
                if start:
                    truncated = True
                    chunk = chunk.partition(b"\n")[2]
                for line in reversed(chunk.split(b"\n")):
                    if not line:
                        continue
                    try:
                        row = sanitize(json.loads(line)) if len(line) <= MAX_RECORD_BYTES else None
                    except (ValueError, TypeError, RecursionError):
                        row = None
                    if row is None:
                        malformed += 1
                    elif level is None or row["level"] == level:
                        records.append(row)
                    if len(records) > offset + limit:
                        break
            if len(records) > offset + limit:
                break
    finally:
        os.close(dfd)
    return {"records": records[offset:offset + limit], "available": available,
            "malformed": malformed, "truncated": truncated,
            "next_offset": offset + limit if len(records) > offset + limit and offset + limit <= 1000 else None}


def logs_router(database):
    router = APIRouter(prefix="/api/logs")

    @router.get("/{source}")
    def logs(request: Request, source: Literal["app", "worker"],
             level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] | None = None,
             offset: int = Query(0, ge=0, le=1000), limit: int = Query(100, ge=1, le=200)):
        if not request.app.state.credentials:
            raise HTTPException(403, "Configure authentication to access logs")
        try:
            return read_tail(database, source, level, offset, limit)
        except OSError:
            raise HTTPException(503, "Log storage unavailable") from None

    return router
