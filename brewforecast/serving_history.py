"""Explicit, auditable serving-volume changes on the brewery's local dates."""
from collections import defaultdict
import json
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


class ServingReplacement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    effective_date: date
    serving_ml: int = Field(gt=0, le=10000000, strict=True)


class ServingCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_recorded_at: str = Field(min_length=1, max_length=50)
    replacement: ServingReplacement | None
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

    @router.post("/{variant_id}/serving-history/{effective_date}/correct")
    def correct_change(variant_id: str, effective_date: date, correction: ServingCorrection):
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM variant_serving_history WHERE variant_id=? AND effective_date=?",
                             (variant_id, effective_date.isoformat())).fetchone()
            if not old:
                raise HTTPException(404, "Serving history entry not found")
            if old["recorded_at"] != correction.expected_recorded_at:
                raise HTTPException(409, "Serving history changed; reload before correcting")
            now = datetime.now(timezone.utc).isoformat()
            new = None
            if correction.replacement:
                replacement_date = correction.replacement.effective_date.isoformat()
                if replacement_date != old["effective_date"] and db.execute(
                    "SELECT 1 FROM variant_serving_history WHERE variant_id=? AND effective_date=?",
                    (variant_id, replacement_date)).fetchone():
                    raise HTTPException(409, "Another serving change exists on the replacement date")
                new = {"variant_id": variant_id, "effective_date": replacement_date,
                       "serving_ml": correction.replacement.serving_ml, "reason": correction.reason,
                       "recorded_at": now}
            db.execute("DELETE FROM variant_serving_history WHERE variant_id=? AND effective_date=?",
                       (variant_id, effective_date.isoformat()))
            if new:
                db.execute("INSERT INTO variant_serving_history VALUES (:variant_id,:effective_date,:serving_ml,:reason,:recorded_at)", new)
            db.execute("INSERT INTO variant_serving_audit(variant_id,old_entry,new_entry,reason,changed_at) VALUES (?,?,?,?,?)",
                       (variant_id, json.dumps(dict(old)), json.dumps(new), correction.reason, now))
            return {"previous": dict(old), "replacement": new, "changed_at": now}

    @router.get("/{variant_id}/serving-audit")
    def serving_audit(variant_id: str):
        with connection(database) as db:
            return [{**dict(row), "old_entry": json.loads(row["old_entry"]), "new_entry": json.loads(row["new_entry"])}
                    for row in db.execute("SELECT * FROM variant_serving_audit WHERE variant_id=? ORDER BY id DESC LIMIT 500",
                                          (variant_id,))]

    return router
