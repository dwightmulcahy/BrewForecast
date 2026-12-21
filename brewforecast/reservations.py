"""Transactional wholesale holds. Receipts and physical stock remain POS-owned."""
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from brewforecast.db import connection
from brewforecast.sync import timestamp
from brewforecast.wholesale import DemandV2, SnapshotV2, project_v2_snapshot

PATH = "/api/v2/wholesale/reservations"


class ReservationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event: DemandV2
    commitments: SnapshotV2


class ReservationChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: str = Field(min_length=1, max_length=80)
    action: Literal["cancel", "fulfill"]
    receipt: str = Field(default="", max_length=100)


def stored_events(db):
    return [DemandV2.model_validate_json(row["event_json"]) for row in db.execute(
        "SELECT event_json FROM wholesale_reservations ORDER BY event_id")]


def combined_events(db, commitments, now, extra=None):
    # A matching CRM event and stored hold are one demand identity; mismatched
    # volume/date cannot be silently resolved or overwrite a persisted hold.
    holds = {e.event_id: e for e in stored_events(db)}
    if extra is not None:
        holds[extra.event_id] = extra
    external = {}
    unique = {}
    for event in commitments.events:
        if unique.setdefault(event.event_id,event) != event:
            raise HTTPException(409, "Conflicting commitment identity")
    for event in unique.values():
        if event.event_id in holds:
            hold = holds[event.event_id]
            fields = ("variant_id", "quantity", "package", "delivery_date")
            if any(getattr(hold, field) != getattr(event, field) for field in fields):
                raise HTTPException(409, "Commitment differs from stored reservation")
            if event.state == "committed" and (hold.state == "cancelled" or (
                hold.state == "reserved" and datetime.fromisoformat(timestamp(hold.expires_at)) <= now
            )):
                holds[event.event_id] = event
        else:
            external[event.event_id] = event
    return SnapshotV2.model_construct(events=[*holds.values(), *external.values()])


def projection(db, commitments, now, extra=None):
    # SQLite's write lock wraps both availability validation and reservation
    # insertion. No synthetic stock event or POS receipt is ever created.
    report = project_v2_snapshot(db, combined_events(db, commitments, now, extra), now)
    report["reservation_mode"] = "durable_and_caller_snapshot"
    if any(row["reconciliation_required"] for row in report["demand"]):
        for stock in report["stocks"]:
            stock["available_to_promise_ml"] = None
    return report


def preview(database, snapshot, *, now=None):
    now = now or datetime.now(timezone.utc)
    with connection(database) as db:
        db.execute("BEGIN")
        return projection(db, snapshot, now)


def reserve(database, request, *, now=None):
    now = now or datetime.now(timezone.utc)
    event = request.event
    if event.state != "reserved" or event.receipt:
        raise HTTPException(422, "A new reservation must be reserved without a receipt")
    original = event.model_dump_json()
    with connection(database) as db:
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT * FROM wholesale_reservations WHERE event_id=?", (event.event_id,)).fetchone()
        if previous:
            if previous["original_json"] != original:
                raise HTTPException(409, "Reservation identity already exists")
            return projection(db, request.commitments, now)
        expiry = datetime.fromisoformat(timestamp(event.expires_at))
        if not now < expiry <= now + timedelta(days=30):
            raise HTTPException(422, "Reservation expiration must be within the next 30 days")
        report = projection(db, request.commitments, now, event)
        row = next(r for r in report["demand"] if r["event_id"] == event.event_id)
        pool = next((s for s in report["stocks"] if (s["beer_id"],s["stock_type"]) ==
                     (row["beer_id"],row["stock_type"])), None)
        if pool is None or pool["available_to_promise_ml"] is None:
            raise HTTPException(409, "Stock or reconciliation is unverified")
        if pool["committed_ml"] > pool["physical_ml"]:
            raise HTTPException(409, "Insufficient unallocated physical stock")
        db.execute("INSERT INTO wholesale_reservations VALUES (?,?,?,?,?)",
                   (event.event_id,original,original,now.isoformat(),now.isoformat()))
        return report


def transition(database, change, *, now=None):
    now = now or datetime.now(timezone.utc)
    with connection(database) as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT event_json FROM wholesale_reservations WHERE event_id=?", (change.event_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Unknown reservation")
        current = DemandV2.model_validate_json(row["event_json"])
        target = "cancelled" if change.action == "cancel" else "fulfilled"
        if (target == "fulfilled") != bool(change.receipt):
            raise HTTPException(422, "Fulfillment requires a receipt; cancellation does not")
        if current.state == target and current.receipt == change.receipt:
            return current.model_dump()
        if current.state != "reserved":
            raise HTTPException(409, "Reservation is already terminal")
        updated = current.model_copy(update={"state":target,"receipt":change.receipt})
        if target == "fulfilled":
            report = projection(db, SnapshotV2(events=[]), now, updated)
            result = next(r for r in report["demand"] if r["event_id"] == change.event_id)
            if not result["pos_matched"]:
                raise HTTPException(409, "Verified, sufficient sale receipt required")
        db.execute("UPDATE wholesale_reservations SET event_json=?,updated_at=? WHERE event_id=?",
                   (updated.model_dump_json(),now.isoformat(),change.event_id))
        return updated.model_dump()
