"""Explicit, auditable serving-volume changes on the brewery's local dates."""
from collections import defaultdict
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from brewforecast.db import connection

BREWERY_TZ = ZoneInfo("America/Costa_Rica")


def serving_history(db):
    history = defaultdict(list)
    for row in db.execute("SELECT * FROM variant_serving_history ORDER BY effective_date DESC"):
        history[row["variant_id"]].append((date.fromisoformat(row["effective_date"]), row["serving_ml"]))
    return history


def serving_ml(mapping, history, instant):
    day = instant.astimezone(BREWERY_TZ).date()
    for effective, volume in history.get(mapping["variant_id"], ()):
        if effective <= day:
            return volume
    return mapping["serving_ml"]


class ServingChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    effective_date: date
    serving_ml: int = Field(gt=0, le=10000000, strict=True)
    reason: str = Field(min_length=10, max_length=500, pattern=r"\S")
    confirm_historical_recalculation: Literal[True]


def serving_history_router(database):
    router = APIRouter(prefix="/api/pos/mappings")

    @router.get("/{variant_id}/serving-history")
    def list_changes(variant_id: str):
        with connection(database) as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM variant_serving_history WHERE variant_id=? ORDER BY effective_date",
                (variant_id,))]

    @router.post("/{variant_id}/serving-history", status_code=201)
    def add_change(variant_id: str, change: ServingChange):
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            mapping = db.execute("SELECT * FROM product_mappings WHERE variant_id=?", (variant_id,)).fetchone()
            if not mapping or mapping["channel"] == "ignored":
                raise HTTPException(422, "A mapped beer variant is required")
            effective = change.effective_date.isoformat()
            old = db.execute("SELECT * FROM variant_serving_history WHERE variant_id=? AND effective_date=?",
                             (variant_id, effective)).fetchone()
            if old:
                if old["serving_ml"] == change.serving_ml and old["reason"] == change.reason:
                    return dict(old)
                raise HTTPException(409, "A serving change already exists on this date")
            entry = {"variant_id": variant_id, "effective_date": effective,
                     "serving_ml": change.serving_ml, "reason": change.reason,
                     "recorded_at": datetime.now(timezone.utc).isoformat()}
            db.execute("""INSERT INTO variant_serving_history
                VALUES (:variant_id,:effective_date,:serving_ml,:reason,:recorded_at)""", entry)
            return entry

    return router
