"""Brewery-wide historical sales; never writes POS or physical inventory."""
import csv
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from brewforecast.db import connection
from brewforecast.pos_monthly_history import pos_monthly_observations, reconcile_months
from brewforecast.monthly_csv import CsvPreview, parse_monthly_csv
from brewforecast.packaging import effective_packaging
from brewforecast.historical_seasonality import historical_profiles
from brewforecast.historical_backtest import historical_backtest

TZ = ZoneInfo("America/Costa_Rica")


class MonthlySale(BaseModel):
    model_config = ConfigDict(extra="forbid")
    month: date
    taproom_pints: int = Field(ge=0, le=10000000, strict=True)
    distribution_kegs: int = Field(ge=0, le=10000000, strict=True)
    distribution_cans: int = Field(ge=0, le=10000000, strict=True)
    pint_ml: int = Field(gt=0, le=10000, strict=True)
    keg_ml: int = Field(gt=0, le=1000000, strict=True)
    can_ml: int = Field(gt=0, le=10000, strict=True)

    @model_validator(mode="after")
    def completed_month(self):
        if self.month.day != 1 or self.month >= datetime.now(TZ).date().replace(day=1):
            raise ValueError("Use the first day of a completed calendar month")
        return self


class MonthlyImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rows: list[MonthlySale] = Field(min_length=1, max_length=600)

    @model_validator(mode="after")
    def unique_months(self):
        if len({row.month for row in self.rows}) != len(self.rows):
            raise ValueError("Duplicate month in import")
        return self


def summary(row):
    result = dict(row)
    result["taproom_ml"] = row["taproom_pints"] * row["pint_ml"]
    result["distribution_keg_ml"] = row["distribution_kegs"] * row["keg_ml"]
    result["distribution_can_ml"] = row["distribution_cans"] * row["can_ml"]
    result["total_ml"] = result["taproom_ml"] + result["distribution_keg_ml"] + result["distribution_can_ml"]
    return result


def monthly_history_router(database):
    router = APIRouter(prefix="/api/history/monthly")

    @router.get("")
    def history():
        with connection(database) as db:
            return [summary(row) for row in db.execute("SELECT * FROM monthly_sales ORDER BY month")]

    @router.get("/unified")
    def unified():
        with connection(database) as db:
            db.execute("BEGIN")
            imported = [summary(row) for row in db.execute("SELECT * FROM monthly_sales ORDER BY month")]
            pos = pos_monthly_observations(db)
            return {**pos, "rows": reconcile_months(imported, pos["rows"])}

    @router.get("/seasonality")
    def seasonality(as_of: date | None = None):
        today = datetime.now(TZ).date()
        cutoff = as_of or today
        if cutoff > today:
            raise HTTPException(422, "Seasonality cutoff cannot be in the future")
        with connection(database) as db:
            return {"as_of": cutoff.isoformat(), "profiles": historical_profiles(db, cutoff)}

    @router.get("/backtest")
    def backtest(as_of: date | None = None):
        today = datetime.now(TZ).date()
        cutoff = as_of or today
        if cutoff > today:
            raise HTTPException(422, "Backtest cutoff cannot be in the future")
        with connection(database) as db:
            return {"as_of": cutoff.isoformat(), "profiles": historical_backtest(db, cutoff),
                    "scope": "aggregate_monthly_sales", "validation": "rolling_one_month_ahead"}

    @router.post("/preview")
    def preview(request: CsvPreview):
        try:
            batch = MonthlyImport.model_validate({"rows": parse_monthly_csv(request)})
        except (ValueError, csv.Error, ValidationError):
            raise HTTPException(422, "Invalid monthly CSV; check columns, counts, dates and duplicate months") from None
        rows = []
        with connection(database) as db:
            db.execute("BEGIN")
            for row in batch.rows:
                values = row.model_dump(mode="json")
                if request.use_saved_packaging:
                    setting = effective_packaging(db, row.month)
                    values.update({key: setting[key] for key in ("pint_ml", "keg_ml", "can_ml")})
                existing = db.execute("SELECT * FROM monthly_sales WHERE month=?", (values["month"],)).fetchone()
                status = "new" if existing is None else (
                    "conflict" if any(existing[key] != value for key, value in values.items()) else "unchanged")
                rows.append({**summary(values), "status": status})
        return {"rows": rows, "importable": all(row["status"] != "conflict" for row in rows),
                "import_payload": {"rows": [{key: row[key] for key in MonthlySale.model_fields} for row in rows]}}

    @router.post("/import")
    def import_months(request: MonthlyImport):
        inserted = unchanged = 0
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            for row in request.rows:
                values = row.model_dump(mode="json")
                existing = db.execute("SELECT * FROM monthly_sales WHERE month=?", (values["month"],)).fetchone()
                if existing:
                    if any(existing[key] != value for key, value in values.items()):
                        raise HTTPException(409, "Conflicting historical month: " + values["month"])
                    unchanged += 1
                    continue
                db.execute("""INSERT INTO monthly_sales
                    (month,taproom_pints,distribution_kegs,distribution_cans,pint_ml,keg_ml,can_ml,imported_at)
                    VALUES (:month,:taproom_pints,:distribution_kegs,:distribution_cans,:pint_ml,:keg_ml,:can_ml,:imported_at)""",
                    {**values, "imported_at": datetime.now(timezone.utc).isoformat()})
                inserted += 1
        return {"inserted": inserted, "unchanged": unchanged}

    return router
