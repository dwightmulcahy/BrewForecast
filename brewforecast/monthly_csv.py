"""Parse aggregate sales files without persisting or exposing financial columns."""
import csv
from datetime import date
from io import StringIO
import re

from pydantic import BaseModel, ConfigDict, Field


class CsvPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=250000)
    pint_ml: int = Field(gt=0, le=10000, strict=True)
    keg_ml: int = Field(gt=0, le=1000000, strict=True)
    old_can_ml: int = Field(gt=0, le=10000, strict=True)
    new_can_ml: int = Field(gt=0, le=10000, strict=True)
    can_change_month: date
    use_saved_packaging: bool = False


def header(value):
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def month_date(year, month):
    names = ("jan", "feb", "mar", "apr", "may", "jun",
             "jul", "aug", "sep", "oct", "nov", "dec")
    value = month.strip().lower()
    full_names = ("january", "february", "march", "april", "may", "june",
                  "july", "august", "september", "october", "november", "december")
    if value.isdecimal():
        number = int(value)
    elif value in names:
        number = names.index(value) + 1
    else:
        number = full_names.index(value) + 1
    return date(int(year), number, 1)


def count(value):
    value = value.strip()
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", value):
        raise ValueError("Expected nonnegative integer count")
    return int(value.replace(",", ""))


def parse_monthly_csv(request):
    if request.can_change_month.day != 1:
        raise ValueError("Can change date must be the first day of a month")
    raw = request.text.lstrip("\ufeff").strip()
    if not raw:
        raise ValueError("Missing CSV header")
    lines = raw.splitlines()
    if lines[0].strip().lower().startswith("monthly volumes & p&l"):
        raw = "\n".join(lines[1:])
    if not raw.strip():
        raise ValueError("Missing CSV header")
    delimiter = "\t" if "\t" in raw.splitlines()[0] else ","
    reader = csv.reader(StringIO(raw), delimiter=delimiter, strict=True)
    try:
        headings = [header(v) for v in next(reader)]
    except StopIteration:
        raise ValueError("Missing CSV header") from None
    aliases = [
        ("year",), ("month",), ("taproompints",),
        ("distrokegs", "distributionkegs", "distrokegsnumber"),
        ("distrocans", "distributioncans", "distrocansnumber"),
    ]
    indexes = []
    for choices in aliases:
        matches = [i for i, h in enumerate(headings) if h in choices]
        if len(matches) != 1:
            raise ValueError("Missing or ambiguous column: " + choices[0])
        indexes.append(matches[0])
    rows = []
    for fields in reader:
        if not any(field.strip() for field in fields):
            continue
        line = reader.line_num
        try:
            year, month, pints, kegs, cans = [fields[i] for i in indexes]
            if header(year) in {"total", "totalavg"}:
                continue
            day = month_date(year, month)
            rows.append({
                "month": day.isoformat(), "taproom_pints": count(pints),
                "distribution_kegs": count(kegs), "distribution_cans": count(cans),
                "pint_ml": request.pint_ml, "keg_ml": request.keg_ml,
                "can_ml": request.old_can_ml if day < request.can_change_month else request.new_can_ml,
            })
        except (ValueError, IndexError):
            raise ValueError(f"Invalid historical row at line {line}") from None
        if len(rows) > 600:
            raise ValueError("Import exceeds 600 monthly rows")
    return rows
