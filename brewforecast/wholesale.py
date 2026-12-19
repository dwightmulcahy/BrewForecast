"""Stateless, read-only wholesale projection. POS remains the sole sales ledger."""

from datetime import datetime, timezone
import hmac
import json
import os
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from brewforecast.db import connection
from brewforecast.inventory import inventory_snapshot
from brewforecast.serving_history import serving_history, serving_ml

PATH = "/api/v1/wholesale/projection"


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
