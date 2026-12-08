"""Production scheduling with exclusive vessel reservations."""
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator

from brewforecast.db import connection
from brewforecast.inventory import validate_physical_pool
from brewforecast.logging_config import event as log_event
from brewforecast.sync import timestamp


class Equipment(BaseModel):
    capacity_ml: int = Field(gt=0, le=100000000)
    active: bool = True


class NewEquipment(Equipment):
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["brewhouse", "fermenter", "brite"]

    @model_validator(mode="after")
    def clean_name(self):
        self.name = self.name.strip()
        if not self.name:
            raise ValueError("Equipment name required")
        return self


class Batch(BaseModel):
    batch_key: str = Field(min_length=1, max_length=100)
    beer_id: int = Field(gt=0)
    brew_date: date
    transfer_date: date
    ready_date: date
    brewhouse_id: int = Field(gt=0)
    fermenter_id: int = Field(gt=0)
    brite_id: int = Field(gt=0)
    draft_ml: int = Field(ge=0, le=100000000)
    can_ml: int = Field(ge=0, le=100000000)

    @model_validator(mode="after")
    def dates_and_yield(self):
        if not self.brew_date < self.transfer_date < self.ready_date:
            raise ValueError("Brew, transfer and ready dates must be strictly ordered")
        if self.draft_ml + self.can_ml <= 0:
            raise ValueError("Expected packaged volume required")
        return self


class Progress(BaseModel):
    status: Literal["brewing", "fermenting", "conditioning", "cancelled"]


class Packaging(BaseModel):
    draft_ml: int = Field(ge=0, le=100000000)
    can_ml: int = Field(ge=0, le=100000000)


def reservations(batch):
    return (
        ("brewhouse", batch["brewhouse_id"], batch["brew_date"], batch["brew_date"]),
        ("fermenter", batch["fermenter_id"], batch["brew_date"], batch["transfer_date"]),
        ("brite", batch["brite_id"], batch["transfer_date"], batch["ready_date"]),
    )


def validate_batch(db, batch, excluding=None):
    beer = db.execute("SELECT * FROM beers WHERE id=? AND active=1", (batch["beer_id"],)).fetchone()
    if not beer:
        raise HTTPException(404, "Active beer not found")
    if beer["supply_type"] == "purchased":
        raise HTTPException(422, "Purchased beer cannot be scheduled for brewing")
    for stock in ("draft", "can"):
        if batch[stock + "_ml"]:
            validate_physical_pool(db, batch["beer_id"], stock)
    total = batch["draft_ml"] + batch["can_ml"]
    for kind, ident, start, end in reservations(batch):
        equipment = db.execute("SELECT * FROM equipment WHERE id=?", (ident,)).fetchone()
        if not equipment or equipment["kind"] != kind or not equipment["active"]:
            raise HTTPException(422, f"Select an active {kind}")
        if total > equipment["capacity_ml"]:
            raise HTTPException(422, f"Batch exceeds {equipment['name']} capacity")
        for existing in db.execute("SELECT * FROM batches WHERE status NOT IN ('cancelled','completed')"):
            if existing["id"] == excluding:
                continue
            for _, other_id, other_start, other_end in reservations(existing):
                if ident == other_id and start <= other_end and other_start <= end:
                    raise HTTPException(409, f"{equipment['name']} conflicts with batch {existing['id']}")


def production_router(database):
    router = APIRouter(prefix="/api/production")

    @router.get("/equipment")
    def equipment():
        with connection(database) as db:
            return [dict(r) for r in db.execute("SELECT * FROM equipment ORDER BY id")]

    @router.post("/equipment", status_code=201)
    def create_equipment(config: NewEquipment):
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT id FROM equipment WHERE name=? COLLATE NOCASE", (config.name,)).fetchone():
                raise HTTPException(409, "Equipment name already used")
            cursor = db.execute("INSERT INTO equipment(name,kind,capacity_ml,active) VALUES (?,?,?,?)",
                                (config.name, config.kind, config.capacity_ml, config.active))
            result = dict(db.execute("SELECT * FROM equipment WHERE id=?", (cursor.lastrowid,)).fetchone())
        log_event("equipment_updated", equipment_id=result["id"])
        return result

    @router.put("/equipment/{ident}")
    def update_equipment(ident: int, config: Equipment):
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT id FROM equipment WHERE id=?", (ident,)).fetchone():
                raise HTTPException(404, "Equipment not found")
            for batch in db.execute("SELECT * FROM batches WHERE status NOT IN ('cancelled','completed')"):
                if any(r[1] == ident for r in reservations(batch)) and (
                    not config.active or batch["draft_ml"] + batch["can_ml"] > config.capacity_ml
                ):
                    raise HTTPException(409, "Equipment reserved by an active batch")
            db.execute("UPDATE equipment SET capacity_ml=?,active=? WHERE id=?",
                       (config.capacity_ml, config.active, ident))
            result = dict(db.execute("SELECT * FROM equipment WHERE id=?", (ident,)).fetchone())
        log_event("equipment_updated", equipment_id=ident)
        return result

    @router.get("/batches")
    def batches():
        with connection(database) as db:
            return [dict(r) for r in db.execute("SELECT * FROM batches ORDER BY brew_date,id")]

    @router.post("/batches", status_code=201)
    def create_batch(batch: Batch):
        values = batch.model_dump(mode="json")
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM batches WHERE batch_key=?", (batch.batch_key,)).fetchone()
            if existing:
                if all(existing[k] == v for k, v in values.items()):
                    return dict(existing)
                raise HTTPException(409, "Batch key already used")
            validate_batch(db, values)
            cursor = db.execute("""INSERT INTO batches
                (batch_key,beer_id,brew_date,transfer_date,ready_date,brewhouse_id,fermenter_id,brite_id,draft_ml,can_ml,status)
                VALUES (:batch_key,:beer_id,:brew_date,:transfer_date,:ready_date,:brewhouse_id,:fermenter_id,:brite_id,:draft_ml,:can_ml,'planned')""", values)
            result = dict(db.execute("SELECT * FROM batches WHERE id=?", (cursor.lastrowid,)).fetchone())
        log_event("batch_created", batch_id=result["id"], beer_id=result["beer_id"])
        return result

    @router.put("/batches/{ident}")
    def reschedule(ident: int, batch: Batch):
        values = batch.model_dump(mode="json")
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM batches WHERE id=?", (ident,)).fetchone()
            if not old:
                raise HTTPException(404, "Batch not found")
            if old["status"] != "planned" or old["batch_key"] != batch.batch_key:
                raise HTTPException(409, "Only planned batches can be rescheduled")
            validate_batch(db, values, ident)
            db.execute("""UPDATE batches SET beer_id=:beer_id,brew_date=:brew_date,
                transfer_date=:transfer_date,ready_date=:ready_date,brewhouse_id=:brewhouse_id,
                fermenter_id=:fermenter_id,brite_id=:brite_id,draft_ml=:draft_ml,can_ml=:can_ml
                WHERE id=:id""", {**values,"id":ident})
            result = dict(db.execute("SELECT * FROM batches WHERE id=?", (ident,)).fetchone())
        log_event("batch_rescheduled", batch_id=ident, batch_status=result["status"])
        return result

    @router.post("/batches/{ident}/status")
    def progress(ident: int, update: Progress):
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            batch = db.execute("SELECT * FROM batches WHERE id=?", (ident,)).fetchone()
            if not batch:
                raise HTTPException(404, "Batch not found")
            transitions = {"planned":"brewing","brewing":"fermenting","fermenting":"conditioning"}
            if batch["status"] == update.status:
                return dict(batch)
            if batch["status"] in ("completed","cancelled") or (
                update.status != "cancelled" and transitions.get(batch["status"]) != update.status
            ):
                raise HTTPException(409, "Invalid batch status transition")
            db.execute("UPDATE batches SET status=? WHERE id=?", (update.status,ident))
            result = dict(db.execute("SELECT * FROM batches WHERE id=?", (ident,)).fetchone())
        log_event("batch_progress", batch_id=ident, batch_status=result["status"])
        return result

    @router.post("/batches/{ident}/complete")
    def complete(ident: int, actual: Packaging):
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            batch = db.execute("SELECT * FROM batches WHERE id=?", (ident,)).fetchone()
            if not batch:
                raise HTTPException(404, "Batch not found")
            if batch["status"] == "completed":
                if batch["draft_ml"] == actual.draft_ml and batch["can_ml"] == actual.can_ml:
                    return dict(batch)
                raise HTTPException(409, "Batch already completed with different quantities")
            if batch["status"] != "conditioning":
                raise HTTPException(409, "Batch must be conditioning before packaging")
            for stock in ("draft", "can"):
                if getattr(actual, stock + "_ml"):
                    validate_physical_pool(db, batch["beer_id"], stock)
            total = actual.draft_ml + actual.can_ml
            capacity = min(db.execute("SELECT capacity_ml FROM equipment WHERE id=?", (r[1],)).fetchone()[0] for r in reservations(batch))
            if not 0 < total <= capacity:
                raise HTTPException(422, "Actual yield must be positive and within equipment capacity")
            at = timestamp(datetime.now(timezone.utc).isoformat())
            for stock, volume in (("draft",actual.draft_ml),("can",actual.can_ml)):
                if volume:
                    db.execute("""INSERT INTO stock_events
                        (event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at)
                        VALUES (?,?,?,?,'packaged',?,?,?)""",
                        (f"production:{ident}:{stock}",batch["beer_id"],stock,at,volume,f"Batch {ident} packaged",at))
            db.execute("UPDATE batches SET status='completed',draft_ml=?,can_ml=? WHERE id=?",
                       (actual.draft_ml,actual.can_ml,ident))
            result = dict(db.execute("SELECT * FROM batches WHERE id=?", (ident,)).fetchone())
        log_event("batch_completed", batch_id=ident, batch_status=result["status"], draft_ml=result["draft_ml"], can_ml=result["can_ml"])
        return result

    return router
