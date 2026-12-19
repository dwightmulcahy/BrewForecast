"""Append-only physical inventory events and reproducible POS depletion."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, AwareDatetime, ConfigDict, model_validator

from brewforecast.db import connection
from brewforecast.logging_config import event as log_event
from brewforecast.sync import timestamp
from brewforecast.loyverse import LoyverseError
from brewforecast.packaging import effective_packaging
from brewforecast.serving_history import serving_history, serving_ml


class StockEvent(BaseModel):
    event_key: str = Field(min_length=1, max_length=100)
    beer_id: int = Field(gt=0)
    stock_type: Literal["draft", "can"]
    occurred_at: AwareDatetime
    kind: Literal["count", "packaged", "waste", "adjustment", "distribution"]
    volume_ml: int | None = Field(default=None, ge=-100000000, le=100000000)
    quantity: Decimal | None = None
    unit: Literal["sixtel", "bbl", "l", "ml", "can"] | None = None
    note: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def validate_event(self):
        if self.event_key.startswith(("production:", "reconciliation:")):
            raise ValueError("Production and reconciliation event keys are reserved")
        if self.occurred_at > datetime.now(timezone.utc):
            raise ValueError("Inventory events cannot be in the future")
        if self.volume_ml is not None:
            if self.quantity is not None or self.unit is not None:
                raise ValueError("Use either volume_ml or quantity/unit")
            validate_signed_volume(self.kind, self.volume_ml)
        else:
            if self.quantity is None or self.unit is None:
                raise ValueError("Quantity and unit are required")
            if not self.quantity.is_finite() or abs(self.quantity) > Decimal("100000000"):
                raise ValueError("Invalid inventory quantity")
            if self.unit == "can" and self.stock_type != "can":
                raise ValueError("Can units require packaged stock")
            if self.unit in ("sixtel", "bbl") and self.stock_type != "draft":
                raise ValueError("Keg units require draft stock")
            if self.kind != "adjustment" and self.quantity < 0:
                raise ValueError("Use positive quantities for counts, receipts, waste and distribution")
        return self


def validate_signed_volume(kind, volume):
    if not -100000000 <= volume <= 100000000:
        raise ValueError("Inventory volume out of range")
    if kind == "count" and volume < 0:
        raise ValueError("Count cannot be negative")
    if kind == "packaged" and volume <= 0:
        raise ValueError("Packaging must add stock")
    if kind in ("waste", "distribution") and volume >= 0:
        raise ValueError("Removal must reduce stock")
    if kind == "adjustment" and not volume:
        raise ValueError("Adjustment cannot be zero")


def canonical_volume_ml(db, event):
    """Convert brewery-friendly quantities once, at the API boundary.

    Stored inventory and all depletion forecasts remain integer milliliters.
    Historical can configuration is chosen by the local Costa Rican event date.
    """
    if event.volume_ml is not None:
        return event.volume_ml
    factors = {
        "sixtel": Decimal("19558"),
        "bbl": Decimal("117347.765"),
        "l": Decimal("1000"),
        "ml": Decimal("1"),
    }
    if event.unit == "can":
        local_date = event.occurred_at.astimezone(ZoneInfo("America/Costa_Rica")).date()
        factor = Decimal(effective_packaging(db, local_date)["can_ml"])
    else:
        factor = factors[event.unit]
    magnitude = int((abs(event.quantity) * factor).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP))
    negative = event.kind in ("waste", "distribution") or (
        event.kind == "adjustment" and event.quantity < 0)
    volume = -magnitude if negative else magnitude
    try:
        validate_signed_volume(event.kind, volume)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    return volume



class EventRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(gt=0)


class EventEdit(EventRevision):
    event: StockEvent


class EventPreview(EventRevision):
    action: Literal["edit", "delete", "restore"]
    event: StockEvent | None = None

    @model_validator(mode="after")
    def required_edit(self):
        if (self.action == "edit") != (self.event is not None):
            raise ValueError("Only edits require an event payload")
        return self


def original_input(event):
    if event.volume_ml is not None:
        return {"original_quantity": None, "original_unit": None}
    return {"original_quantity": format(event.quantity, "f"), "original_unit": event.unit}


def editable_event(db, event_id, expected_revision, action):
    row = db.execute("SELECT * FROM stock_events WHERE id=?", (event_id,)).fetchone()
    if row is None:
        raise HTTPException(404, "Inventory event not found")
    old = dict(row)
    if old["event_key"].startswith(("production:", "reconciliation:")):
        raise HTTPException(403, "Production and reconciliation inventory events cannot be edited")
    if old["revision"] != expected_revision:
        raise HTTPException(409, "Inventory event changed; reload before editing")
    if action == "restore":
        if old["deleted_at"] is None:
            raise HTTPException(409, "Inventory event is not deleted")
    elif old["deleted_at"] is not None:
        raise HTTPException(409, "Deleted inventory event must be restored first")
    return old


def validate_physical_pool(db, beer_id, stock_type):
    beer = db.execute("SELECT * FROM beers WHERE id=?", (beer_id,)).fetchone()
    if not beer:
        raise HTTPException(404, "Beer not found")
    shared = beer["can_inventory_mode"] == "on_demand"
    if (stock_type == "can" and (shared or not beer["can_enabled"])) or (
            stock_type == "draft" and not (beer["draft_enabled"] or shared)):
        raise HTTPException(422, "Inventory pool is not enabled for this beer")


def apply_event_change(db, old, action, event=None):
    if action == "edit":
        if event.event_key != old["event_key"]:
            raise HTTPException(422, "Inventory event key cannot be changed")
        validate_physical_pool(db, event.beer_id, event.stock_type)
        values = {**event.model_dump(exclude={"quantity", "unit"}), **original_input(event)}
        values["occurred_at"] = timestamp(event.occurred_at.isoformat())
        values["volume_ml"] = canonical_volume_ml(db, event)
        values["id"] = old["id"]
        db.execute("""UPDATE stock_events SET beer_id=:beer_id,stock_type=:stock_type,
            occurred_at=:occurred_at,kind=:kind,volume_ml=:volume_ml,note=:note,
            original_quantity=:original_quantity,original_unit=:original_unit,
            revision=revision+1 WHERE id=:id""", values)
    elif action == "delete":
        db.execute("UPDATE stock_events SET deleted_at=?,revision=revision+1 WHERE id=?",
                   (timestamp(datetime.now(timezone.utc).isoformat()), old["id"]))
    elif action == "restore":
        db.execute("UPDATE stock_events SET deleted_at=NULL,revision=revision+1 WHERE id=?",
                   (old["id"],))
    else:
        raise ValueError("Unsupported inventory event action")
    return dict(db.execute("SELECT * FROM stock_events WHERE id=?", (old["id"],)).fetchone())


def impact_for(db, before, after, old, updated):
    affected = {(old["beer_id"], old["stock_type"]),
                (updated["beer_id"], updated["stock_type"])}
    first = {(s["beer_id"], s["stock_type"]): s for s in before["stocks"]}
    last = {(s["beer_id"], s["stock_type"]): s for s in after["stocks"]}
    rows = []
    for key in sorted(affected):
        a, b = first[key], last[key]
        old_ml, new_ml = a["volume_ml"], b["volume_ml"]
        rows.append({"beer_id": key[0], "stock_type": key[1], "name": b["name"],
                     "before_ml": old_ml, "after_ml": new_ml,
                     "delta_ml": new_ml - old_ml if old_ml is not None and new_ml is not None else None})
    return rows


def actor_from_request(request):
    configured = request.app.state.credentials
    return configured[0] if configured else "local"


def audit_event_change(db, old, updated, action, actor):
    db.execute("""INSERT INTO stock_event_audit(event_id,action,old_event,new_event,changed_at,actor)
        VALUES (?,?,?,?,?,?)""",
        (old["id"], action, json.dumps(old, sort_keys=True), json.dumps(updated, sort_keys=True),
         timestamp(datetime.now(timezone.utc).isoformat()), actor))


def inventory_snapshot(db):
    beers = [dict(r) for r in db.execute("SELECT * FROM beers ORDER BY name")]
    mappings = {r["variant_id"]: dict(r) for r in db.execute("SELECT * FROM product_mappings")}
    beer_by_id = {beer["id"]: beer for beer in beers}
    history = serving_history(db)
    states = {}
    for beer in beers:
        for stock_type in ("draft", "can"):
            args = (beer["id"], stock_type)
            count = db.execute("""SELECT * FROM stock_events WHERE beer_id=? AND stock_type=?
                AND kind='count' AND deleted_at IS NULL ORDER BY occurred_at DESC,id DESC LIMIT 1""", args).fetchone()
            state = {"beer_id": beer["id"], "name": beer["name"], "stock_type": stock_type,
                     "counted_at": count["occurred_at"] if count else None,
                     "volume_ml": None, "pos_consumed_ml": 0, "manual_delta_ml": 0,
                     "keg_ml": beer["keg_ml"],
                     "physical_pool": bool((beer["draft_enabled"] or beer["can_inventory_mode"] == "on_demand")
                         if stock_type == "draft" else (beer["can_enabled"] and beer["can_inventory_mode"] == "separate"))}
            if count:
                state["volume_ml"] = count["volume_ml"]
                state["manual_delta_ml"] = db.execute("""SELECT COALESCE(SUM(volume_ml),0)
                    FROM stock_events WHERE beer_id=? AND stock_type=? AND kind!='count'
                    AND deleted_at IS NULL
                    AND (occurred_at>? OR (occurred_at=? AND id>?))""",
                    (*args, count["occurred_at"], count["occurred_at"], count["id"])).fetchone()[0]
            states[args] = state
    unmapped = set()
    invalid = 0
    for row in db.execute("SELECT payload FROM pos_records WHERE resource='receipts'"):
        receipt = json.loads(row[0])
        if receipt.get("cancelled_at"):
            continue
        # A financial refund does not imply returned, sellable beer.
        if receipt.get("receipt_type") == "REFUND":
            continue
        if receipt.get("receipt_type") != "SALE":
            invalid += 1
            continue
        try:
            sold_at = timestamp(receipt.get("receipt_date") or receipt.get("created_at"))
        except LoyverseError:
            invalid += 1
            continue
        for line in receipt.get("line_items", []):
            identity = line.get("variant_id")
            mapping = mappings.get(identity)
            if mapping is None:
                unmapped.add(str(identity or "(missing variant)"))
                continue
            if mapping["channel"] == "ignored":
                continue
            beer = beer_by_id[mapping["beer_id"]]
            shared = beer["can_inventory_mode"] == "on_demand"
            stock_type = "can" if mapping["channel"] == "can" and not shared else "draft"
            state = states[(mapping["beer_id"], stock_type)]
            if not state["counted_at"] or sold_at <= state["counted_at"]:
                continue
            try:
                quantity = Decimal(str(line.get("quantity")))
                if not quantity.is_finite() or quantity <= 0 or quantity > 1000000:
                    raise ValueError("Invalid quantity")
                used = int((quantity * serving_ml(mapping, history, datetime.fromisoformat(sold_at))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            except (InvalidOperation, ValueError):
                invalid += 1
                continue
            if shared and mapping["channel"] in ("draft", "can"):
                loss = beer["can_loss_bps"] if mapping["channel"] == "can" else beer["loss_bps"]
                used = int((Decimal(used) * 10000 / (10000 - loss)).quantize(
                    Decimal("1"), rounding=ROUND_HALF_UP))
            state["pos_consumed_ml"] += used
    for state in states.values():
        if state["volume_ml"] is not None:
            state["volume_ml"] += state["manual_delta_ml"] - state["pos_consumed_ml"]
        state["negative_stock"] = state["volume_ml"] is not None and state["volume_ml"] < 0
    # Display human-readable catalog names without changing UUID-based mapping identity.
    # A missing or stale POS catalog must never be mistaken for an absent sale.
    catalog_names = {}
    if unmapped:
        for row in db.execute("SELECT payload FROM pos_records WHERE resource='items'"):
            try:
                item = json.loads(row[0])
            except (TypeError, ValueError):
                continue
            if not isinstance(item, dict) or not isinstance(item.get("variants"), list):
                continue
            for variant in item["variants"]:
                if not isinstance(variant, dict):
                    continue
                identity = variant.get("variant_id") or variant.get("id")
                if identity not in unmapped:
                    continue
                parts = [item.get("item_name") or item.get("name"),
                         variant.get("sku"), variant.get("option1_value"),
                         variant.get("option2_value"), variant.get("option3_value")]
                display = " · ".join(str(part).strip() for part in parts
                                     if isinstance(part, (str, int)) and str(part).strip())
                if display:
                    catalog_names[identity] = display
    unmapped_ids = sorted(unmapped)
    watermark = db.execute("SELECT watermark FROM sync_state WHERE resource='receipts'").fetchone()
    return {"stocks": list(states.values()), "unmapped_variants": unmapped_ids,
            "unmapped_products": [{"variant_id": identity,
                                   "display_name": catalog_names.get(identity, identity)}
                                  for identity in unmapped_ids],
            "invalid_receipt_count": invalid, "receipt_watermark": watermark[0] if watermark else None}


def inventory_router(database):
    router = APIRouter(prefix="/api/inventory")

    @router.get("")
    def inventory():
        with connection(database) as db:
            db.execute("BEGIN")
            return inventory_snapshot(db)

    @router.get("/events")
    def events():
        with connection(database) as db:
            return [dict(r) for r in db.execute("SELECT * FROM stock_events ORDER BY occurred_at DESC,id DESC LIMIT 500")]

    @router.post("/events", status_code=201)
    def add_event(event: StockEvent):
        values = {**event.model_dump(exclude={"quantity", "unit"}), **original_input(event)}
        values["occurred_at"] = timestamp(event.occurred_at.isoformat())
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            values["volume_ml"] = canonical_volume_ml(db, event)
            existing = db.execute("SELECT * FROM stock_events WHERE event_key=?", (event.event_key,)).fetchone()
            if existing:
                if all(Decimal(existing[k]) == Decimal(v) if k == 'original_quantity' and existing[k] is not None and v is not None else existing[k] == v for k, v in values.items()):
                    return dict(existing)
                raise HTTPException(409, "Event key already used")
            validate_physical_pool(db, event.beer_id, event.stock_type)
            cursor = db.execute("""INSERT INTO stock_events
                (event_key,beer_id,stock_type,occurred_at,kind,volume_ml,note,recorded_at,original_quantity,original_unit)
                VALUES (:event_key,:beer_id,:stock_type,:occurred_at,:kind,:volume_ml,:note,:recorded_at,:original_quantity,:original_unit)""",
                {**values, "recorded_at": timestamp(datetime.now(timezone.utc).isoformat())})
            result = dict(db.execute("SELECT * FROM stock_events WHERE id=?", (cursor.lastrowid,)).fetchone())
        log_event("inventory_recorded", event_id=result["id"], beer_id=result["beer_id"],
                  stock_type=result["stock_type"], kind=result["kind"], volume_ml=result["volume_ml"])
        return result


    @router.post("/events/{event_id}/preview")
    def preview_event(event_id: int, request: EventPreview):
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            old = editable_event(db, event_id, request.expected_revision, request.action)
            before = inventory_snapshot(db)
            db.execute("SAVEPOINT inventory_preview")
            updated = apply_event_change(db, old, request.action, request.event)
            after = inventory_snapshot(db)
            impact = impact_for(db, before, after, old, updated)
            db.execute("ROLLBACK TO SAVEPOINT inventory_preview")
            db.execute("RELEASE SAVEPOINT inventory_preview")
            return {"action": request.action, "event_id": event_id, "impact": impact,
                    "warning": "Physical counts reset subsequent inventory baselines; "
                               "changes are recalculated chronologically."}

    @router.put("/events/{event_id}")
    def edit_event(event_id: int, edit: EventEdit, request: Request):
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            old = editable_event(db, event_id, edit.expected_revision, "edit")
            updated = apply_event_change(db, old, "edit", edit.event)
            audit_event_change(db, old, updated, "edit", actor_from_request(request))
        log_event("inventory_event_edited", event_id=event_id)
        return updated

    @router.delete("/events/{event_id}")
    def delete_event(event_id: int, revision: EventRevision, request: Request):
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            old = editable_event(db, event_id, revision.expected_revision, "delete")
            updated = apply_event_change(db, old, "delete")
            audit_event_change(db, old, updated, "delete", actor_from_request(request))
        log_event("inventory_event_deleted", event_id=event_id)
        return updated

    @router.post("/events/{event_id}/restore")
    def restore_event(event_id: int, revision: EventRevision, request: Request):
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            old = editable_event(db, event_id, revision.expected_revision, "restore")
            updated = apply_event_change(db, old, "restore")
            audit_event_change(db, old, updated, "restore", actor_from_request(request))
        log_event("inventory_event_restored", event_id=event_id)
        return updated

    @router.get("/events/{event_id}/audit")
    def event_audit(event_id: int):
        with connection(database) as db:
            if not db.execute("SELECT id FROM stock_events WHERE id=?", (event_id,)).fetchone():
                raise HTTPException(404, "Inventory event not found")
            return [dict(row) for row in db.execute("""SELECT * FROM stock_event_audit
                WHERE event_id=? ORDER BY id DESC LIMIT 100""", (event_id,))]

    return router
