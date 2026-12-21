"""Production scheduling with exclusive vessel reservations."""
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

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



class SlotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    beer_id: int = Field(gt=0)
    earliest_brew_date: date
    latest_ready_date: date
    fermentation_days: int = Field(ge=1, le=180)
    conditioning_days: int = Field(ge=1, le=180)
    draft_ml: int = Field(ge=0, le=100000000)
    can_ml: int = Field(ge=0, le=100000000)

    @model_validator(mode="after")
    def validate_window(self):
        days = (self.latest_ready_date - self.earliest_brew_date).days
        if not 0 < days <= 365 or not self.draft_ml + self.can_ml:
            raise ValueError("Positive volume and a planning window of up to 365 days required")
        return self


class PlanningItem(SlotRequest):
    request_id: str = Field(min_length=1, max_length=100)
    priority: int = Field(ge=1, le=5)


class EquipmentOutage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    equipment_id: int = Field(gt=0)
    start: date
    end: date

    @model_validator(mode="after")
    def ordered(self):
        if not 0 <= (self.end - self.start).days <= 365:
            raise ValueError("Outage must be ordered and no longer than 365 days")
        return self


class PlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requests: list[PlanningItem] = Field(min_length=1, max_length=50)
    outages: list[EquipmentOutage] = Field(default_factory=list, max_length=100)
    brewing_weekdays: set[int] = Field(default_factory=lambda: set(range(7)), min_length=1, max_length=7)
    cleaning_days: int = Field(default=0, ge=0, le=30)

    @model_validator(mode="after")
    def validate_plan(self):
        if not self.brewing_weekdays <= set(range(7)):
            raise ValueError("Brewing weekdays must be between 0 (Monday) and 6 (Sunday)")
        if len({item.request_id for item in self.requests}) != len(self.requests):
            raise ValueError("Duplicate request IDs")
        return self


def cleaned_end(end, cleaning_days):
    return end + timedelta(days=min(cleaning_days, (date.max - end).days))


def reserve(occupied, batch, cleaning_days):
    for _, ident, start, end in reservations(batch):
        occupied.setdefault(ident, []).append((date.fromisoformat(start),
                                              cleaned_end(date.fromisoformat(end), cleaning_days)))


def existing_reservations(db, cleaning_days=0):
    occupied = {}
    for batch in db.execute("SELECT * FROM batches WHERE status NOT IN ('cancelled','completed')"):
        reserve(occupied, batch, cleaning_days)
    return occupied


def preview_slot(db, request, *, occupied=None, cleaning_days=0, brewing_weekdays=range(7), hypothetical=()):
    """Read-only earliest feasible insertion into existing exclusive reservations."""
    beer = db.execute("SELECT * FROM beers WHERE id=? AND active=1", (request.beer_id,)).fetchone()
    if not beer:
        raise HTTPException(404, "Active beer not found")
    if beer["supply_type"] == "purchased":
        raise HTTPException(422, "Purchased beer cannot be scheduled for brewing")
    for stock in ("draft", "can"):
        if getattr(request, stock + "_ml"):
            validate_physical_pool(db, request.beer_id, stock)
    total = request.draft_ml + request.can_ml
    equipment = [dict(row) for row in db.execute(
        "SELECT * FROM equipment WHERE active=1 AND capacity_ml>=? ORDER BY capacity_ml,id", (total,))]
    equipment.extend(item for item in hypothetical if item["capacity_ml"] >= total)
    kinds = ("brewhouse", "fermenter", "brite")
    by_kind = {kind: [item["id"] for item in equipment if item["kind"] == kind] for kind in kinds}
    unavailable = [kind for kind in kinds if not by_kind[kind]]
    if unavailable:
        return {"status": "infeasible", "reason": "insufficient_active_capacity", "equipment_kinds": unavailable}
    if occupied is None:
        occupied = existing_reservations(db, cleaning_days)
    duration = request.fermentation_days + request.conditioning_days
    days = (request.latest_ready_date - request.earliest_brew_date).days - duration
    if days < 0:
        return {"status": "infeasible", "reason": "production_lead_time_exceeds_window"}
    blocked = set()
    allowed_days = [request.earliest_brew_date + timedelta(days=offset) for offset in range(days + 1)
                    if (request.earliest_brew_date + timedelta(days=offset)).weekday() in brewing_weekdays]
    if not allowed_days:
        return {"status":"infeasible","reason":"no_allowed_brewing_day"}
    for brew in allowed_days:
        transfer = brew + timedelta(days=request.fermentation_days)
        ready = transfer + timedelta(days=request.conditioning_days)
        choices = {}
        for kind, start, end in (("brewhouse", brew, brew), ("fermenter", brew, transfer), ("brite", transfer, ready)):
            for ident in by_kind[kind]:
                if not any(start <= other_end and other_start <= cleaned_end(end, cleaning_days)
                           for other_start, other_end in occupied.get(ident, ())):
                    choices[kind + "_id"] = ident
                    break
            else:
                blocked.add(kind)
        if len(choices) == 3:
            return {"status": "feasible", "reason": "earliest_available_slot",
                    "proposal": {"beer_id": request.beer_id, "brew_date": brew.isoformat(),
                                 "transfer_date": transfer.isoformat(), "ready_date": ready.isoformat(),
                                 "draft_ml": request.draft_ml, "can_ml": request.can_ml, **choices}}
    return {"status": "infeasible", "reason": "existing_equipment_reservations",
            "equipment_kinds": sorted(blocked)}


def preview_plan(db, plan):
    occupied = existing_reservations(db, plan.cleaning_days)
    existing_conflicts = []
    for outage in plan.outages:
        if not db.execute("SELECT id FROM equipment WHERE id=?", (outage.equipment_id,)).fetchone():
            raise HTTPException(404, "Outage equipment not found")
        if any(outage.start <= end and start <= outage.end
               for start,end in occupied.get(outage.equipment_id, ())):
            existing_conflicts.append(outage.equipment_id)
    for outage in plan.outages:
        occupied.setdefault(outage.equipment_id, []).append((outage.start,outage.end))
    results = []
    for item in sorted(plan.requests, key=lambda item: (item.priority,item.latest_ready_date,item.request_id)):
        result = preview_slot(db,item,occupied=occupied,cleaning_days=plan.cleaning_days,
                              brewing_weekdays=plan.brewing_weekdays)
        if result["status"] == "feasible":
            reserve(occupied,result["proposal"],plan.cleaning_days)
        results.append({"request_id":item.request_id,"priority":item.priority,**result})
    return {"method":"priority_earliest_feasible_insertion","read_only":True,
            "existing_outage_conflicts":sorted(set(existing_conflicts)), "results":results}


class NamedScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    plan: PlanRequest


class ScenarioComparison(BaseModel):
    model_config = ConfigDict(extra="forbid")
    baseline: PlanRequest
    alternatives: list[NamedScenario] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def unique_names(self):
        names = {scenario.name.strip().casefold() for scenario in self.alternatives}
        if "" in names or "baseline" in names or len(names) != len(self.alternatives):
            raise ValueError("Scenario names must be distinct and cannot be baseline")
        return self


def scenario_summary(db, plan):
    result = preview_plan(db, plan)
    requested = sum(item.draft_ml + item.can_ml for item in plan.requests)
    scheduled = sum(row["proposal"]["draft_ml"] + row["proposal"]["can_ml"]
                    for row in result["results"] if row["status"] == "feasible")
    bottlenecks = {}
    for row in result["results"]:
        for kind in row.get("equipment_kinds", ()):
            bottlenecks[kind] = bottlenecks.get(kind, 0) + 1
    return {**result, "requested_ml": requested, "scheduled_ml": scheduled,
            "unscheduled_ml": requested - scheduled, "bottleneck_request_counts": bottlenecks}


def compare_scenarios(db, comparison):
    baseline = scenario_summary(db, comparison.baseline)
    alternatives = []
    for alternative in comparison.alternatives:
        report = scenario_summary(db, alternative.plan)
        alternatives.append({"name": alternative.name, **report,
                             "delta_scheduled_ml": report["scheduled_ml"] - baseline["scheduled_ml"],
                             "delta_unscheduled_ml": report["unscheduled_ml"] - baseline["unscheduled_ml"]})
    return {"read_only": True, "baseline": baseline, "alternatives": alternatives}


class CapacityAddition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["brewhouse", "fermenter", "brite"]
    capacity_ml: int = Field(gt=0, le=100000000)


class CapacityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slot: SlotRequest
    additions: list[CapacityAddition] = Field(default_factory=list, max_length=10)
    outages: list[EquipmentOutage] = Field(default_factory=list, max_length=100)
    brewing_weekdays: set[int] = Field(default_factory=lambda: set(range(7)), min_length=1, max_length=7)
    cleaning_days: int = Field(default=0, ge=0, le=30)

    @model_validator(mode="after")
    def validate_weekdays(self):
        if not self.brewing_weekdays <= set(range(7)):
            raise ValueError("Brewing weekdays must be between 0 and 6")
        return self


def capacity_benchmark(db, request, hypothetical):
    slot = request.slot
    volume = slot.draft_ml + slot.can_ml
    days = (slot.latest_ready_date - slot.earliest_brew_date).days + 1
    equipment = [dict(row) for row in db.execute(
        "SELECT * FROM equipment WHERE active=1 AND capacity_ml>=?", (volume,))]
    equipment.extend(item for item in hypothetical if item["capacity_ml"] >= volume)
    stage_days = {"brewhouse":1, "fermenter":slot.fermentation_days+1,
                  "brite":slot.conditioning_days+1}
    bounds = {}
    for kind, duration in stage_days.items():
        # Relax weekday, cleanup, sequencing and existing reservation limits
        # for a defensible theoretical upper bound, never a production target.
        count = sum(item["kind"] == kind for item in equipment)
        bounds[kind] = count * (days // duration)
    theoretical = min(bounds.values())
    occupied = existing_reservations(db, request.cleaning_days)
    for outage in request.outages:
        if not db.execute("SELECT id FROM equipment WHERE id=?", (outage.equipment_id,)).fetchone():
            raise HTTPException(404, "Outage equipment not found")
        occupied.setdefault(outage.equipment_id, []).append((outage.start,outage.end))
    proposals = []
    while True:
        result = preview_slot(db, slot, occupied=occupied, cleaning_days=request.cleaning_days,
                              brewing_weekdays=request.brewing_weekdays, hypothetical=hypothetical)
        if result["status"] != "feasible":
            break
        if len(proposals) >= 100:
            break
        proposals.append(result["proposal"])
        reserve(occupied, result["proposal"], request.cleaning_days)
    capped = result["status"] == "feasible"
    return {"theoretical_upper_batches":theoretical,
            "theoretical_upper_ml":theoretical*volume,
            "equipment_upper_batches":bounds,
            "theoretical_bottlenecks":[kind for kind,bound in bounds.items() if bound==theoretical],
            "feasible_batches":len(proposals), "feasible_ml":len(proposals)*volume,
            "proposals":proposals, "search_capped":capped,
            "limiting_result":{"status":"search_capped"} if capped else result}


def compare_capacity(db, request):
    baseline = capacity_benchmark(db, request, ())
    additions = [{"id":-index, **item.model_dump()} for index,item in enumerate(request.additions,1)]
    expanded = capacity_benchmark(db, request, additions)
    return {"read_only":True,"method":"fixed_recipe_greedy_feasible_vs_relaxed_upper_bound",
            "baseline":baseline,"expanded":expanded,"hypothetical_equipment":additions,
            "delta_feasible_ml":expanded["feasible_ml"]-baseline["feasible_ml"],
            "delta_theoretical_upper_ml":expanded["theoretical_upper_ml"]-baseline["theoretical_upper_ml"]}


def production_router(database):
    router = APIRouter(prefix="/api/production")

    @router.post("/slot-preview")
    def slot_preview(request: SlotRequest):
        with connection(database) as db:
            db.execute("BEGIN")
            return preview_slot(db, request)

    @router.post("/plan-preview")
    def plan_preview(plan: PlanRequest):
        with connection(database) as db:
            db.execute("BEGIN")
            return preview_plan(db, plan)

    @router.post("/scenario-comparison")
    def scenario_comparison(comparison: ScenarioComparison):
        with connection(database) as db:
            db.execute("BEGIN")
            return compare_scenarios(db, comparison)

    @router.post("/capacity-benchmark")
    def benchmark_capacity(request: CapacityRequest):
        with connection(database) as db:
            db.execute("BEGIN")
            return compare_capacity(db, request)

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
