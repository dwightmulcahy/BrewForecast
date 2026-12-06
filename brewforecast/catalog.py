"""Beer configuration and explicit POS variant mappings."""
from datetime import datetime, timezone
import json
import sqlite3
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator

from brewforecast.db import connection


class Beer(BaseModel):
    name: str = Field(min_length=1, max_length=120, pattern=r"\S")
    style: str = Field(default="", max_length=120)
    keg_ml: int = Field(default=19558, gt=0, le=1000000)
    loss_bps: int = Field(default=400, ge=0, lt=10000)
    lead_days: int = Field(default=21, ge=0, le=365)
    safety_days: int = Field(default=7, ge=0, le=365)
    batch_yield_ml: int = Field(default=0, ge=0, le=100000000)
    active: bool = True
    supply_type: Literal['house_brewed', 'purchased'] = 'house_brewed'
    supplier: str = Field(default='', max_length=120)
    purchase_lead_days: int = Field(default=7, ge=0, le=365)
    draft_enabled: bool = True
    can_enabled: bool = True
    can_inventory_mode: Literal["separate", "on_demand"] = "separate"
    can_ml: int = Field(default=355, gt=0, le=10000)
    can_loss_bps: int = Field(default=0, ge=0, lt=10000)

    @model_validator(mode="after")
    def validate_formats(self):
        if not self.draft_enabled and not self.can_enabled:
            raise ValueError("Enable at least one sales format")
        if self.can_inventory_mode == "on_demand" and (
            not self.can_enabled or self.supply_type == "purchased"
        ):
            raise ValueError("On-demand cans require enabled house-brewed cans")
        return self


class Mapping(BaseModel):
    beer_id: int | None = Field(default=None, gt=0)
    serving_ml: int = Field(default=0, ge=0, le=10000000)
    channel: Literal["draft", "can", "distribution", "ignored"]

    @model_validator(mode="after")
    def validate_mapping(self):
        if self.channel == "ignored":
            if self.beer_id is not None or self.serving_ml != 0:
                raise ValueError("Ignored variants cannot consume beer")
        elif self.beer_id is None or self.serving_ml == 0:
            raise ValueError("Beer and serving volume required")
        return self


class MappingCorrection(BaseModel):
    expected: Mapping
    replacement: Mapping
    reason: str = Field(min_length=10, max_length=500, pattern=r"\S")
    confirm_historical_recalculation: Literal[True]


def catalog_router(database):
    router = APIRouter(prefix="/api")

    @router.get("/beers")
    def beers():
        with connection(database) as db:
            return [dict(row) for row in db.execute("SELECT * FROM beers ORDER BY name")]

    @router.post("/beers", status_code=201)
    def create_beer(beer: Beer):
        try:
            with connection(database) as db:
                cursor = db.execute("""INSERT INTO beers
                    (name, style, keg_ml, loss_bps, lead_days, safety_days, batch_yield_ml, active, supply_type, supplier, purchase_lead_days, draft_enabled, can_enabled, can_inventory_mode, can_ml, can_loss_bps)
                    VALUES (:name, :style, :keg_ml, :loss_bps, :lead_days, :safety_days, :batch_yield_ml, :active, :supply_type, :supplier, :purchase_lead_days, :draft_enabled, :can_enabled, :can_inventory_mode, :can_ml, :can_loss_bps)""",
                    beer.model_dump())
                return {"id": cursor.lastrowid, **beer.model_dump()}
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Beer name already exists") from None

    @router.put("/beers/{beer_id}")
    def update_beer(beer_id: int, beer: Beer):
        try:
            with connection(database) as db:
                db.execute("BEGIN IMMEDIATE")
                old = db.execute("SELECT * FROM beers WHERE id=?", (beer_id,)).fetchone()
                if old and any(old[key] != getattr(beer, key) for key in
                               ("supply_type", "draft_enabled", "can_enabled", "can_inventory_mode")):
                    if db.execute("SELECT 1 FROM stock_events WHERE beer_id=? LIMIT 1", (beer_id,)).fetchone() or db.execute(
                        "SELECT 1 FROM product_mappings WHERE beer_id=? LIMIT 1", (beer_id,)
                    ).fetchone() or db.execute("SELECT 1 FROM batches WHERE beer_id=? LIMIT 1", (beer_id,)).fetchone():
                        raise HTTPException(409, "Existing stock, batches or mappings require reconciliation before changing sales formats")
                cursor = db.execute("""UPDATE beers SET name=:name, style=:style,
                    keg_ml=:keg_ml, loss_bps=:loss_bps, lead_days=:lead_days,
                    safety_days=:safety_days, batch_yield_ml=:batch_yield_ml, active=:active,
                    supply_type=:supply_type, supplier=:supplier, purchase_lead_days=:purchase_lead_days
                    , draft_enabled=:draft_enabled, can_enabled=:can_enabled,
                    can_inventory_mode=:can_inventory_mode, can_ml=:can_ml, can_loss_bps=:can_loss_bps
                    WHERE id=:id""", {"id": beer_id, **beer.model_dump()})
                if not cursor.rowcount:
                    raise HTTPException(404, "Beer not found")
                return {"id": beer_id, **beer.model_dump()}
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Beer name already exists") from None

    @router.get("/pos/variants")
    def variants():
        with connection(database) as db:
            mappings = {r["variant_id"]: dict(r) for r in db.execute("SELECT * FROM product_mappings")}
            result = []
            for row in db.execute("SELECT payload FROM pos_records WHERE resource='items'"):
                item = json.loads(row[0])
                for variant in item.get("variants", []):
                    identity = variant.get("variant_id") or variant.get("id")
                    if identity:
                        result.append({"variant_id": identity, "item_name": item.get("item_name"),
                                       "deleted_at": item.get("deleted_at"), "variant": variant,
                                       "mapping": mappings.get(identity)})
            return result

    @router.put("/pos/mappings/{variant_id}")
    def set_mapping(variant_id: str, mapping: Mapping):
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            known = any(
                (v.get("variant_id") or v.get("id")) == variant_id
                for row in db.execute("SELECT payload FROM pos_records WHERE resource='items'")
                for v in json.loads(row[0]).get("variants", [])
            )
            if not known:
                raise HTTPException(404, "POS variant not found")
            existing = db.execute("SELECT * FROM product_mappings WHERE variant_id=?", (variant_id,)).fetchone()
            if existing:
                if all(existing[key] == value for key, value in mapping.model_dump().items()):
                    return dict(existing)
                raise HTTPException(409, "Mapping already exists; historical remapping requires reconciliation")
            try:
                db.execute("INSERT INTO product_mappings VALUES (?, ?, ?, ?)",
                           (variant_id, mapping.beer_id, mapping.serving_ml, mapping.channel))
            except sqlite3.IntegrityError:
                raise HTTPException(422, "Beer not found") from None
            return {"variant_id": variant_id, **mapping.model_dump()}

    @router.post("/pos/mappings/{variant_id}/correct")
    def correct_mapping(variant_id: str, correction: MappingCorrection):
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM product_mappings WHERE variant_id=?", (variant_id,)).fetchone()
            if not old:
                raise HTTPException(404, "Mapping not found")
            expected = correction.expected.model_dump()
            replacement = correction.replacement.model_dump()
            if any(old[k] != v for k, v in expected.items()):
                raise HTTPException(409, "Mapping changed; reload before correcting")
            if expected == replacement:
                return dict(old)
            try:
                db.execute("""UPDATE product_mappings SET beer_id=:beer_id,
                    serving_ml=:serving_ml,channel=:channel WHERE variant_id=:variant_id""",
                    {**replacement,"variant_id":variant_id})
            except sqlite3.IntegrityError:
                raise HTTPException(422, "Beer not found") from None
            db.execute("""INSERT INTO mapping_audit(variant_id,old_mapping,new_mapping,reason,changed_at)
                VALUES (?,?,?,?,?)""", (variant_id,json.dumps(expected),json.dumps(replacement),
                correction.reason,datetime.now(timezone.utc).isoformat()))
            return {"variant_id":variant_id,**replacement}

    @router.get("/pos/mapping-audit")
    def mapping_audit():
        with connection(database) as db:
            return [dict(row) for row in db.execute("SELECT * FROM mapping_audit ORDER BY id DESC LIMIT 500")]

    return router
