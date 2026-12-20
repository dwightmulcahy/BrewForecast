"""Read-only monthly POS observations; activity is not proof of coverage."""
from collections import defaultdict
from hashlib import sha256
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
from zoneinfo import ZoneInfo

from brewforecast.loyverse import LoyverseError
from brewforecast.packaging import effective_packaging
from brewforecast.sync import timestamp
from brewforecast.serving_history import serving_history, serving_ml

TZ = ZoneInfo("America/Costa_Rica")
CHANNELS = {"draft": ("taproom_pints", "pint_ml"),
            "distribution": ("distribution_kegs", "keg_ml"),
            "can": ("distribution_cans", "can_ml")}


def pos_monthly_observations(db, *, now=None, requested_month=None):
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(TZ).date()
    mappings = {r["variant_id"]: dict(r) for r in
                db.execute("SELECT * FROM product_mappings")}
    history = serving_history(db)
    months = defaultdict(lambda: {"quantities": defaultdict(Decimal),
                                 "first_receipt_day": None, "last_receipt_day": None,
                                 "actual_sales": defaultdict(Decimal), "actual_refunds": defaultdict(Decimal),
                                 "unmapped_lines": 0, "invalid_lines": 0, "receipt_hashes": []})
    unmapped_details = {}
    invalid_receipts = 0
    for row in db.execute("SELECT record_id,payload FROM pos_records WHERE resource='receipts' ORDER BY record_id"):
        receipt = json.loads(row["payload"])
        try:
            instant = datetime.fromisoformat(timestamp(receipt.get("receipt_date") or receipt.get("created_at")))
        except LoyverseError:
            invalid_receipts += 1
            continue
        if instant > now:
            invalid_receipts += 1
            continue
        day = instant.astimezone(TZ).date()
        month = day.replace(day=1)
        bucket = months[month]
        evidence = {"id": row["record_id"], "receipt": receipt,
                    "channels": [mappings.get(line.get("variant_id"), {}).get("channel") for line in receipt.get("line_items", [])]}
        bucket["receipt_hashes"].append(sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest())
        iso = day.isoformat()
        bucket["first_receipt_day"] = min(bucket["first_receipt_day"] or iso, iso)
        bucket["last_receipt_day"] = max(bucket["last_receipt_day"] or iso, iso)
        if receipt.get("cancelled_at"):
            continue
        kind = receipt.get("receipt_type")
        if kind not in ("SALE", "REFUND"):
            invalid_receipts += 1
            continue
        for line in receipt.get("line_items", []):
            mapping = mappings.get(line.get("variant_id"), {})
            channel = mapping.get("channel")
            if channel == "ignored":
                continue
            if channel not in CHANNELS:
                bucket["unmapped_lines"] += 1
                if month == requested_month:
                    identity = line.get("variant_id")
                    detail = unmapped_details.setdefault(identity, {
                        "variant_id": identity, "item_name": line.get("item_name"),
                        "variant_name": line.get("variant_name"), "sku": line.get("sku"),
                        "line_count": 0, "first_day": iso, "last_day": iso})
                    detail["line_count"] += 1
                    detail["first_day"] = min(detail["first_day"], iso)
                    detail["last_day"] = max(detail["last_day"], iso)
                continue
            try:
                quantity = Decimal(str(line.get("quantity")))
                if not quantity.is_finite() or not 0 < abs(quantity) <= 1000000:
                    raise ValueError("Invalid quantity")
                if kind == "SALE" and quantity < 0:
                    raise ValueError("Negative sale")
            except (InvalidOperation, ValueError):
                bucket["invalid_lines"] += 1
                continue
            bucket["quantities"][channel] += abs(quantity) * (-1 if kind == "REFUND" else 1)
            actual_key = "actual_refunds" if kind == "REFUND" else "actual_sales"
            bucket[actual_key][channel] += abs(quantity) * serving_ml(mapping, history, instant)
    watermark = db.execute("SELECT watermark FROM sync_state WHERE resource='receipts'").fetchone()
    verified = {r["month"]: dict(r) for r in db.execute("SELECT * FROM pos_month_verification")}
    for key in verified:
        month = date.fromisoformat(key)
        if month < today.replace(day=1):
            months[month]
    if requested_month is not None:
        months[requested_month]
    rows = []
    first_observed = min((month for month, bucket in months.items()
                          if bucket["first_receipt_day"]), default=None)
    for month, bucket in sorted(months.items()):
        sizes = effective_packaging(db, month)
        result = {"month": month.isoformat(), "source": "pos",
                  "status": "partial" if month == today.replace(day=1) else "unverified",
                  "eligible_for_seasonality": False,
                  "first_receipt_day": bucket["first_receipt_day"],
                  "last_receipt_day": bucket["last_receipt_day"],
                  "unmapped_lines": bucket["unmapped_lines"], "invalid_lines": bucket["invalid_lines"]}
        for channel, (quantity_key, size_key) in CHANNELS.items():
            result[quantity_key] = float(bucket["quantities"][channel])
            result[size_key] = sizes[size_key]
        for channel, (quantity_key, size_key) in CHANNELS.items():
            volume_key = {"draft": "taproom_ml", "distribution": "distribution_keg_ml",
                          "can": "distribution_can_ml"}[channel]
            result[volume_key] = int((bucket["quantities"][channel] * sizes[size_key]).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP))
        result["total_ml"] = sum(result[k] for k in ("taproom_ml", "distribution_keg_ml", "distribution_can_ml"))
        # Bind approval to the observed quantities, dates and mapping quality.
        # A late receipt or mapping correction must not silently preserve approval.
        result["fingerprint"] = sha256(json.dumps({"summary": result, "receipts": bucket["receipt_hashes"]}, sort_keys=True).encode()).hexdigest()
        # Distinct from the legacy package-equivalent monthly report and its
        # verification fingerprint. A refund is not proof of a physical return.
        result["receipt_serving_volume"] = {
            "basis": "effective_dated_variant_mapping",
            **{metric + "_ml": {
                channel: int(bucket[metric][channel].quantize(Decimal("1"), rounding=ROUND_HALF_UP))
                for channel in CHANNELS
            } for metric in ("actual_sales", "actual_refunds")}
        }
        if month == requested_month:
            result["unmapped_products"] = list(unmapped_details.values())
        approval = verified.get(result["month"])
        blockers = []
        if month >= today.replace(day=1):
            blockers.append("month_in_progress")
        if not sync_covers_month(watermark[0] if watermark else None, month):
            blockers.append("sync_before_month_end")
        if invalid_receipts:
            blockers.append("invalid_receipts")
        if result["unmapped_lines"]:
            blockers.append("unmapped_lines")
        if result["invalid_lines"]:
            blockers.append("invalid_lines")
        # A first observed month beginning late may be a partial initial import.
        # Never infer zero sales for a month without receipt evidence.
        auto_blockers = list(blockers)
        if not bucket["first_receipt_day"]:
            auto_blockers.append("no_receipt_evidence")
        elif month == first_observed and bucket["first_receipt_day"] != month.isoformat():
            auto_blockers.append("initial_month_coverage_unknown")
        nonnegative = all(result[k] >= 0 for k in
                          ("taproom_ml", "distribution_keg_ml", "distribution_can_ml"))
        result["reconciliation_blockers"] = auto_blockers
        result["verification_blockers"] = blockers
        result["confidence"] = "observed"
        if not auto_blockers:
            result["status"] = "reconciled"
            result["confidence"] = "reconciled"
            result["eligible_for_seasonality"] = nonnegative
        if approval and approval["fingerprint"] == result["fingerprint"] and not blockers:
            result["status"] = "complete"
            result["confidence"] = ("independently_verified" if "External report: " in approval["note"]
                                    else "manually_attested")
            result["confirmed_zero"] = all(result[k] == 0 for k in
                ("taproom_ml", "distribution_keg_ml", "distribution_can_ml"))
            result["eligible_for_seasonality"] = nonnegative
            result["verified_at"] = approval["verified_at"]
            result["verification_note"] = approval["note"]
        rows.append(result)
    return {"rows": rows, "last_successful_sync": watermark[0] if watermark else None,
            "invalid_receipts": invalid_receipts, "coverage": "unverified"}


def sync_covers_month(watermark, month):
    """A sync past month-end is necessary, never sufficient, for approval."""
    from calendar import monthrange
    from datetime import timedelta
    end = month + timedelta(days=monthrange(month.year, month.month)[1])
    try:
        synced = datetime.fromisoformat(timestamp(watermark)).astimezone(TZ)
    except LoyverseError:
        return False
    return synced.date() >= end


def reconcile_months(csv_rows, pos_rows):
    """Prefer imported completed totals over unverified POS observations."""
    by_month = {r["month"]: {**r, "source": "csv", "status": "complete",
                             "confidence": "imported",
                             "eligible_for_seasonality": True} for r in csv_rows}
    for row in pos_rows:
        month = row["month"]
        if month in by_month:
            by_month[month]["pos_observation"] = row
        else:
            by_month[month] = row
    return [by_month[m] for m in sorted(by_month)]


def eligible_monthly_rows(db, *, now=None):
    """Use imported, reconciled or manually verified nonnegative months."""
    imported = [dict(row) for row in db.execute("SELECT * FROM monthly_sales ORDER BY month")]
    observations = pos_monthly_observations(db, now=now)["rows"]
    return [row for row in reconcile_months(imported, observations)
            if row["eligible_for_seasonality"]]
