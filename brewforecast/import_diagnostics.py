"""Read-only diagnostics; receipt activity is not proof of complete history."""
from datetime import datetime, timedelta, timezone
import json
from zoneinfo import ZoneInfo

from brewforecast.sync import timestamp
from brewforecast.loyverse import LoyverseError


def receipt_history(db, *, now=None, tz=None):
    now = now or datetime.now(timezone.utc)
    tz = tz or ZoneInfo("America/Costa_Rica")
    today = now.astimezone(tz).date()
    days = set()
    counts = {"sale": 0, "refund": 0, "cancelled": 0, "invalid": 0}
    for row in db.execute("SELECT payload FROM pos_records WHERE resource='receipts'"):
        receipt = json.loads(row[0])
        try:
            day = datetime.fromisoformat(timestamp(receipt.get("receipt_date") or receipt.get("created_at"))).astimezone(tz).date()
        except LoyverseError:
            counts["invalid"] += 1
            continue
        if day > today:
            counts["invalid"] += 1
            continue
        if receipt.get("cancelled_at"):
            counts["cancelled"] += 1
        elif receipt.get("receipt_type") == "SALE":
            counts["sale"] += 1
        elif receipt.get("receipt_type") == "REFUND":
            counts["refund"] += 1
        else:
            counts["invalid"] += 1
            continue
        if day < today:
            days.add(day)
    ordered = sorted(days)
    gaps = []
    for left, right in zip(ordered, ordered[1:]):
        missing = (right - left).days - 1
        if missing >= 7:
            gaps.append({"start": (left + timedelta(days=1)).isoformat(),
                         "end": (right - timedelta(days=1)).isoformat(), "days": missing})
    trailing = (today - ordered[-1]).days - 1 if ordered else None
    row = db.execute("SELECT watermark FROM sync_state WHERE resource='receipts'").fetchone()
    watermark = row[0] if row else None
    try:
        age = now - datetime.fromisoformat(timestamp(watermark))
        current = timedelta(0) <= age <= timedelta(hours=24)
    except LoyverseError:
        current = False
    return {
        "receipt_counts": counts,
        "first_receipt_day": ordered[0].isoformat() if ordered else None,
        "last_receipt_day": ordered[-1].isoformat() if ordered else None,
        "days_with_receipts": len(ordered),
        "receipt_free_gaps": gaps,
        "trailing_receipt_free_days": trailing,
        "watermark": watermark,
        "sync_current": current,
        "completeness": "unverified",
        "warning": "Receipt-free days may reflect closures or incomplete history; a current watermark does not prove historical completeness.",
    }
