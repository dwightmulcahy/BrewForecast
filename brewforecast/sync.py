"""Persist minimal POS records and advance a watermark only on success."""
from datetime import datetime, timedelta, timezone
import json
import fcntl
from pathlib import Path
import tempfile
import time

from brewforecast.logging_config import event

from brewforecast.db import connection
from brewforecast.loyverse import LoyverseError


def timestamp(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("Missing timezone")
        return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (AttributeError, ValueError, TypeError):
        raise LoyverseError("Invalid POS timestamp") from None


def api_timestamp(value):
    """Loyverse requires exactly three fractional digits and a UTC Z suffix."""
    return datetime.fromisoformat(timestamp(value)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def normalize(resource, row, *, observed_at=None):
    key = "receipt_number" if resource == "receipts" else "id"
    identity = row.get(key)
    if not isinstance(identity, str) or not identity:
        raise LoyverseError("Missing POS record identifier")
    if resource == "categories":
        # Categories have no modification timestamp. Order snapshots by observation time.
        timestamp(row.get("created_at"))
        if row.get("deleted_at") is not None:
            timestamp(row["deleted_at"])
        updated = observed_at
    else:
        updated = timestamp(row.get("updated_at"))
    if resource == "receipts":
        payload = {k: row.get(k) for k in (
            "receipt_number", "receipt_type", "refund_for", "store_id",
            "receipt_date", "created_at", "cancelled_at", "updated_at"
        )}
        lines = row.get("line_items")
        if not isinstance(lines, list) or any(not isinstance(line, dict) for line in lines):
            raise LoyverseError("Invalid receipt lines")
        payload["line_items"] = [{k: line.get(k) for k in (
            "id", "item_id", "variant_id", "quantity", "item_name", "variant_name"
        )} for line in lines]
    else:
        payload = {k: row.get(k) for k in (
            "id", "item_name", "name", "category_id", "deleted_at", "updated_at"
        )}
        if resource == "items":
            variants = row.get("variants", [])
            if not isinstance(variants, list) or any(not isinstance(v, dict) for v in variants):
                raise LoyverseError("Invalid item variants")
            payload["variants"] = [{k: v.get(k) for k in ("variant_id", "id", "sku", "option1_value", "option2_value", "option3_value")} for v in variants]
    return identity, updated, json.dumps(payload, ensure_ascii=False)


def synchronize(path, client, resource, *, now=None):
    if resource not in {"receipts", "items", "stores", "categories"}:
        raise ValueError("Unsupported POS resource")
    # Serialize cooperating manual and scheduled syncs across processes.
    # Keep the lock file inode stable: never unlink it.
    path = Path(path).resolve()
    lock_path = path.with_name(path.name + ".pos-sync.lock")
    with lock_path.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _synchronize(path, client, resource, now=now)


def _synchronize(path, client, resource, *, now):
    upper_wire = api_timestamp((now or datetime.now(timezone.utc)).isoformat())
    upper = timestamp(upper_wire)
    with connection(path) as db:
        previous = db.execute("SELECT watermark FROM sync_state WHERE resource=?", (resource,)).fetchone()
    filters = {} if resource == "categories" else {"updated_at_max": upper_wire}
    if previous and resource != "categories":
        lower = datetime.fromisoformat(previous[0]) - timedelta(minutes=5)
        filters["updated_at_min"] = api_timestamp(lower.isoformat())
    if resource in {"items", "stores", "categories"}:
        filters["show_deleted"] = "true"
    count = 0
    started = time.monotonic()
    mode = "snapshot" if resource == "categories" else "incremental" if previous else "initial"
    event("sync_progress", resource=resource, outcome="started", mode=mode, records=0)
    # Stage only normalized, allowlisted data in an anonymous temporary file
    # on the persistent volume, not the small container /tmp tmpfs.
    with tempfile.TemporaryFile(mode="w+t", encoding="utf-8", dir=path.parent) as staged:
        for page_number, page in enumerate(client.pages(resource, **filters), 1):
            for row in page:
                identity, updated, payload = normalize(resource, row, observed_at=upper)
                if updated > upper:
                    raise LoyverseError("POS record exceeds synchronization upper bound")
                staged.write(json.dumps((resource, identity, updated, payload)) + "\n")
                count += 1
            event("sync_progress", resource=resource, outcome="staged", mode=mode,
                  page=page_number, page_records=len(page), records=count,
                  duration_ms=round((time.monotonic()-started)*1000, 2))
        staged.seek(0)
        event("sync_progress", resource=resource, outcome="committing", mode=mode, records=count)
        # Only the local import holds the production write lock.
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            db.executemany("""INSERT INTO pos_records VALUES (?, ?, ?, ?)
                ON CONFLICT(resource, record_id) DO UPDATE SET
                updated_at=excluded.updated_at, payload=excluded.payload
                WHERE excluded.updated_at >= pos_records.updated_at""",
                (json.loads(line) for line in staged))
            db.execute("""INSERT INTO sync_state VALUES (?, ?)
                ON CONFLICT(resource) DO UPDATE SET watermark=MAX(watermark, excluded.watermark)""",
                (resource, upper))
    return count
