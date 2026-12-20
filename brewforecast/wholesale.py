"""Stateless, read-only wholesale projection. POS remains the sole sales ledger."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hmac
import json
import os
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from brewforecast.db import connection
from brewforecast.inventory import inventory_snapshot
from brewforecast.serving_history import BREWERY_TZ, serving_history, serving_ml
from brewforecast.loyverse import LoyverseError
from brewforecast.sync import timestamp

PATH = "/api/v1/wholesale/projection"
V2_PATH = "/api/v2/wholesale/projection"


def permitted(header):
    secret = os.environ.get("BREWFORECAST_WHOLESALE_TOKEN", "")
    return len(secret) >= 32 and hmac.compare_digest(
        header.encode(), ("Bearer " + secret).encode()
    )


class Demand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    event_id: str = Field(min_length=1, max_length=80)
    variant_id: str = Field(min_length=1, max_length=100)
    quantity: int = Field(gt=0, le=1000000)
    package: Literal["draft", "can", "sixtel"]
    state: Literal["potential", "committed", "fulfilled", "cancelled"]
    receipt: str = Field(default="", max_length=100)


class Snapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[Demand] = Field(max_length=1000)


def project(database, snapshot):
    unique = {}
    for event in snapshot.events:
        if unique.setdefault(event.event_id, event) != event:
            raise HTTPException(409, "Conflicting demand identity")
    with connection(database) as db:
        db.execute("BEGIN")
        inventory = inventory_snapshot(db)
        variants = {
            r["variant_id"]: r
            for r in db.execute(
                "SELECT * FROM product_mappings WHERE channel != 'ignored'"
            )
        }
        rows = []
        history = serving_history(db)
        now = datetime.now(timezone.utc)
        for event in unique.values():
            mapping = variants.get(event.variant_id)
            if not mapping:
                raise HTTPException(422, "Unmapped variant")
            expected_channel = {"draft": "draft", "can": "can", "sixtel": "distribution"}[event.package]
            if mapping["channel"] != expected_channel:
                raise HTTPException(422, "Package does not match the POS variant channel")
            receipt = db.execute(
                "SELECT payload FROM pos_records WHERE resource='receipts' AND record_id=?",
                (event.receipt,),
            ).fetchone()
            sale = json.loads(receipt[0]) if receipt else {}
            matched = (
                sale.get("receipt_type") == "SALE"
                and not sale.get("cancelled_at")
                and any(
                    line.get("variant_id") == event.variant_id
                    for line in sale.get("line_items", [])
                )
            )
            state = (
                "fulfilled" if matched and event.state != "cancelled" else event.state
            )
            volume = serving_ml(mapping, history, now) * event.quantity
            rows.append(
                {
                    "event_id": event.event_id,
                    "beer_id": mapping["beer_id"],
                    "package": event.package,
                    "state": state,
                    "volume_ml": volume,
                    "committed_ml": volume if state == "committed" else 0,
                    "pos_matched": matched,
                }
            )
        return {
            "version": 1,
            "generated_at": now.isoformat(),
            "demand": rows,
            "receipt_watermark": inventory["receipt_watermark"],
            "stocks": inventory["stocks"],
            "capacity": [
                dict(r)
                for r in db.execute(
                    "SELECT id,kind,capacity_ml FROM equipment WHERE active=1 ORDER BY id"
                )
            ],
            "schedule": [
                dict(r)
                for r in db.execute(
                    "SELECT beer_id,brew_date,ready_date,draft_ml,can_ml,status FROM batches "
                    "WHERE status NOT IN ('completed','cancelled') ORDER BY ready_date,id"
                )
            ],
        }


class DemandV2(Demand):
    state: Literal["potential", "committed", "reserved", "fulfilled", "cancelled"]
    delivery_date: str = Field(min_length=10,max_length=10)
    expires_at: str | None = Field(default=None,max_length=50)
    probability_pct: int = Field(default=0,ge=0,le=100)

    @model_validator(mode="after")
    def validate_dates(self):
        try:
            if date.fromisoformat(self.delivery_date).isoformat() != self.delivery_date:
                raise ValueError("Noncanonical delivery date")
            if self.expires_at is not None:
                timestamp(self.expires_at)
        except (ValueError,LoyverseError):
            raise ValueError("Use an ISO delivery date and timezone-qualified expiration") from None
        if self.state == "reserved" and self.expires_at is None:
            raise ValueError("Reservation expiration required")
        return self


class SnapshotV2(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[DemandV2] = Field(max_length=1000)


def strict_receipt_quantity(db, receipt_id, variant_id):
    record = db.execute("SELECT payload FROM pos_records WHERE resource='receipts' AND record_id=?",
                        (receipt_id,)).fetchone()
    if not record:
        return Decimal(0)
    receipt = json.loads(record[0])
    if receipt.get("receipt_type") != "SALE" or receipt.get("cancelled_at"):
        return Decimal(0)
    try:
        timestamp(receipt.get("receipt_date") or receipt.get("created_at"))
        total = Decimal(0)
        for line in receipt.get("line_items", []):
            if line.get("variant_id") != variant_id:
                continue
            quantity = Decimal(str(line.get("quantity")))
            if not quantity.is_finite() or not 0 < quantity <= 1000000:
                return Decimal(0)
            total += quantity
        return total
    except (LoyverseError, InvalidOperation, ValueError):
        return Decimal(0)


def stock_fresh(inventory, now):
    try:
        watermark = datetime.fromisoformat(timestamp(inventory["receipt_watermark"]))
    except LoyverseError:
        return False
    return (now - timedelta(hours=24) <= watermark <= now + timedelta(minutes=5)
            and not inventory["unmapped_variants"] and not inventory["invalid_receipt_count"])


def project_v2(database, snapshot, *, now=None):
    """Conservative snapshot ATP, not stored reservations or guaranteed delivery."""
    now = now or datetime.now(timezone.utc)
    unique = {}
    for event in snapshot.events:
        if unique.setdefault(event.event_id,event) != event:
            raise HTTPException(409,"Conflicting demand identity")
    with connection(database) as db:
        db.execute("BEGIN")
        inventory = inventory_snapshot(db)
        fresh = stock_fresh(inventory,now)
        variants = {r["variant_id"]:r for r in db.execute("""SELECT m.*,b.can_inventory_mode,b.draft_enabled,
            b.can_enabled,b.loss_bps,b.can_loss_bps FROM product_mappings m JOIN beers b ON m.beer_id=b.id
            WHERE m.channel!='ignored' AND b.active=1""")}
        history = serving_history(db)
        claimed = defaultdict(int)
        for event in unique.values():
            if event.receipt and event.state != "cancelled":
                claimed[(event.receipt,event.variant_id)] += event.quantity
        matched = {key:strict_receipt_quantity(db,*key) >= quantity for key,quantity in claimed.items()}
        rows = []
        commitments = defaultdict(int)
        for event in unique.values():
            mapping = variants.get(event.variant_id)
            if not mapping:
                raise HTTPException(422,"Active mapped variant required")
            channel = {"draft":"draft","can":"can","sixtel":"distribution"}[event.package]
            if mapping["channel"] != channel:
                raise HTTPException(422,"Package does not match the POS variant channel")
            if not (mapping["can_enabled"] if channel == "can" else mapping["draft_enabled"]):
                raise HTTPException(422,"Requested package is disabled")
            shared = mapping["can_inventory_mode"] == "on_demand"
            pool = "can" if channel == "can" and not shared else "draft"
            delivery = datetime.combine(date.fromisoformat(event.delivery_date),time.min,BREWERY_TZ)
            commercial = serving_ml(mapping,history,delivery) * event.quantity
            loss = mapping["can_loss_bps"] if shared and channel == "can" else mapping["loss_bps"] if shared and channel == "draft" else 0
            physical = int((Decimal(commercial)*10000/(10000-loss)).quantize(Decimal("1"),rounding=ROUND_HALF_UP))
            state = event.state
            pos_matched = matched.get((event.receipt,event.variant_id),False) and state != "cancelled"
            if pos_matched:
                state = "fulfilled"
            elif state == "reserved" and datetime.fromisoformat(timestamp(event.expires_at)) <= now:
                state = "expired"
            committed = physical if state in ("committed","reserved") else 0
            commitments[(mapping["beer_id"],pool)] += committed
            rows.append({"event_id":event.event_id,"beer_id":mapping["beer_id"],"stock_type":pool,
                         "delivery_date":event.delivery_date,"state":state,"pos_matched":pos_matched,
                         "commercial_ml":commercial,"physical_ml":physical,"committed_ml":committed,
                         "anticipated_ml":physical*event.probability_pct/100 if state=="potential" else 0,
                         "reconciliation_required": bool(event.receipt and not pos_matched and state!="cancelled")
                                                    or state=="fulfilled" and not pos_matched})
        active_beers = {row[0] for row in db.execute("SELECT id FROM beers WHERE active=1")}
        stocks = []
        for stock in inventory["stocks"]:
            if stock["beer_id"] not in active_beers or not stock["physical_pool"]:
                continue
            committed = commitments[(stock["beer_id"],stock["stock_type"])]
            physical = stock["volume_ml"]
            stocks.append({"beer_id":stock["beer_id"],"stock_type":stock["stock_type"],
                           "physical_ml":physical,"committed_ml":committed,
                           "available_to_promise_ml":max(0,physical-committed) if fresh and physical is not None else None})
        return {"version":2,"generated_at":now.isoformat(),"receipt_watermark":inventory["receipt_watermark"],
                "fresh":fresh,"reservation_mode":"caller_snapshot_only","demand":rows,"stocks":stocks,
                "schedule":[dict(r) for r in db.execute("SELECT beer_id,ready_date,draft_ml,can_ml,status FROM batches "
                           "WHERE status NOT IN ('completed','cancelled') ORDER BY ready_date,id")]}
