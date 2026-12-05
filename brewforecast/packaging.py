"""Effective-dated defaults for future historical imports, not inventory mappings."""
from datetime import date

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from brewforecast.db import connection


class PackagingSetting(BaseModel):
    model_config = ConfigDict(extra="forbid")
    effective_month: date
    pint_ml: int = Field(gt=0, le=10000, strict=True)
    keg_ml: int = Field(gt=0, le=1000000, strict=True)
    can_ml: int = Field(gt=0, le=10000, strict=True)

    @field_validator("effective_month")
    @classmethod
    def month_start(cls, value):
        if value.day != 1:
            raise ValueError("Effective date must be first day of month")
        return value


class PackagingEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    setting: PackagingSetting
    expected: PackagingSetting | None = None


def effective_packaging(db, month):
    return dict(db.execute(
        "SELECT * FROM packaging_settings WHERE effective_month<=? ORDER BY effective_month DESC LIMIT 1",
        (month.isoformat(),)).fetchone())


def packaging_router(database):
    router = APIRouter(prefix="/api/history/packaging")

    @router.get("")
    def settings():
        with connection(database) as db:
            return [dict(row) for row in db.execute("SELECT * FROM packaging_settings ORDER BY effective_month")]

    @router.put("")
    def edit(request: PackagingEdit):
        values = request.setting.model_dump(mode="json")
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM packaging_settings WHERE effective_month=?",
                             (values["effective_month"],)).fetchone()
            expected = request.expected.model_dump(mode="json") if request.expected else None
            if (dict(old) if old else None) != expected:
                raise HTTPException(409, "Packaging setting changed; reload before editing")
            db.execute("""INSERT INTO packaging_settings VALUES (:effective_month,:pint_ml,:keg_ml,:can_ml)
                ON CONFLICT(effective_month) DO UPDATE SET pint_ml=excluded.pint_ml,
                keg_ml=excluded.keg_ml,can_ml=excluded.can_ml""", values)
        return values

    return router
