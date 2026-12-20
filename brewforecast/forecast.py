"""Conservative daily demand forecasting with explicit history quality."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
import math
import os
from statistics import mean
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, StrictBool

from brewforecast.db import connection
from brewforecast.inventory import inventory_snapshot
from brewforecast.import_diagnostics import receipt_history
from brewforecast.loyverse import LoyverseError
from brewforecast.sync import timestamp
from brewforecast.seasonal import seasonal_candidate, project_monthly, combined_candidate, project_combined, project_calendar
from brewforecast.hybrid import hybrid_candidate
from brewforecast import safety_stock
from brewforecast.horizon_backtest import evaluate_horizons, exclude_receipt_gaps
from brewforecast.pos_monthly_history import eligible_monthly_rows
from brewforecast.serving_history import serving_history, serving_ml

WINDOWS = (7, 30, 90)
MIN_DAYS = 14


def estimate(values, method):
    if method == "weighted":
        return sum(weight * mean(values[-window:]) for window, weight in zip(WINDOWS, (.5, .35, .15)))
    return mean(values[-int(method):])


def weekday_estimate(history, target):
    """Use recent observations for the actual weekday; never compress missing days."""
    recent = [(day, volume) for day, volume in history if target - timedelta(days=56) <= day < target]
    matching = [volume for day, volume in recent if day.weekday() == target.weekday()]
    return mean(matching) if len(matching) >= 3 else estimate([v for _, v in history], "30")


def select_model(values, dates=None, today=None, *, annual_history=(), monthly_rows=(), historical_channel=None):
    if len(values) < MIN_DAYS:
        return None
    methods = ("30", "7", "90", "weighted")
    # Rolling one-observation-ahead validation, never train on the target.
    errors = {}
    for method in methods:
        errors[method] = mean(abs(estimate(values[:i], method) - values[i])
                              for i in range(max(7, len(values) - 28), len(values)))
    history = list(zip(dates, values)) if dates is not None else []
    if len(history) >= 42 and today is not None:
        # Compare candidates against exactly the same held-out observations.
        errors["weekday"] = mean(abs(weekday_estimate(history[:i], history[i][0]) - values[i])
                                 for i in range(max(7, len(values) - 28), len(values)))
        methods += ("weekday",)
    monthly = None
    combined = None
    if annual_history and len(history) >= 42 and today is not None:
        candidate = seasonal_candidate(annual_history, history[-28:], today)
        if candidate is not None:
            monthly, errors["annual_seasonal"] = candidate
            methods += ("annual_seasonal",)
        candidate = combined_candidate(annual_history, history[-28:], today)
        if candidate is not None:
            combined, errors["annual_weekday"] = candidate
            methods += ("annual_weekday",)
    if monthly_rows and historical_channel and len(history) >= 56 and today is not None:
        candidate = hybrid_candidate(history, monthly_rows, history[-28:], today, historical_channel)
        if candidate is not None:
            hybrid, errors['historical_hybrid'] = candidate
            methods += ('historical_hybrid',)
    method = min(methods, key=errors.get)
    profile = [weekday_estimate(history, today + timedelta(days=i)) for i in range(7)] if method == "weekday" else None
    monthly = monthly if method == "annual_seasonal" else None
    combined = hybrid if method == "historical_hybrid" else combined if method == "annual_weekday" else None
    daily = (combined[today.month - 1][today.weekday()] if combined is not None else
             monthly[today.month - 1] if monthly is not None else
             mean(profile) if profile is not None else estimate(values, method))
    return {"method": method, "daily_ml": daily,
            "daily_profile_ml": profile, "monthly_profile_ml": monthly, "month_weekday_profile_ml": combined,
            "backtest_mae_ml": errors[method], "observed_days": len(values),
            "averages_ml": {str(w): mean(values[-w:]) for w in WINDOWS}}


def project(stock, daily, lead, safety, today):
    if stock is None:
        return {"status": "missing_count"}
    if daily <= 0:
        return {"status": "no_observed_demand"}
    days = max(0, stock) / daily
    until_brew = days - lead - safety
    return {"status": "brew_now" if until_brew <= 0 else "scheduled",
            "days_remaining": round(days, 2),
            "stockout_date": (today + timedelta(days=min(36500, math.floor(days)))).isoformat(),
            "brew_date": (today + timedelta(days=max(0, min(36500, math.floor(until_brew))))).isoformat(),
            "reorder_ml": math.ceil(daily * (lead + safety))}


def project_with_receipts(stock, daily, lead, safety, today, receipts):
    """Conditional projection; incoming beer cannot repair an earlier stockout."""
    baseline = project(stock, daily, lead, safety, today)
    if stock is None or daily <= 0:
        return baseline
    balance = max(0, stock)
    cursor = today
    for receipt in sorted(receipts, key=lambda r: r["ready_date"]):
        arrival = date.fromisoformat(receipt["ready_date"])
        # Overdue receipts are not assumed to have arrived.
        if arrival < today:
            continue
        elapsed = (arrival - cursor).days
        if balance <= daily * elapsed:
            break
        balance -= daily * elapsed
        balance += receipt["volume_ml"]
        cursor = arrival
    remaining = (cursor - today).days + balance / daily
    result = project(remaining * daily, daily, lead, safety, today)
    result["assumes_scheduled_receipts"] = True
    return result


def project_daily(stock, profile, lead, safety, today, receipts=()):
    """Project a repeating seven-day demand profile starting on today's date.

    Receipts are conditional, available at start of day; stop at first depletion.
    Skip whole weeks between receipts for bounded runtime even at very low demand.
    """
    daily = mean(profile)
    baseline = project(stock, daily, lead, safety, today)
    if stock is None or daily <= 0:
        return baseline
    arrivals = defaultdict(float)
    for receipt in receipts:
        offset = (date.fromisoformat(receipt["ready_date"]) - today).days
        if 0 <= offset <= 36500:
            arrivals[offset] += receipt["volume_ml"]
    balance = max(0, stock)
    day = 0
    weekly = sum(profile)
    pending = iter(sorted(arrivals))
    next_arrival = next(pending, None)
    if balance > 0:
        while day < 36500:
            if day == next_arrival:
                balance += arrivals[day]
                next_arrival = next(pending, None)
            # Skip only full weeks that leave positive inventory, and never
            # jump over the next scheduled receipt.
            horizon = min(36500, next_arrival if next_arrival is not None else 36500)
            weeks = min((horizon - day) // 7, max(0, math.ceil(balance / weekly) - 1))
            if weeks:
                balance -= weeks * weekly
                day += weeks * 7
                continue
            demand = profile[day % 7]
            if demand > 0 and balance <= demand:
                day += balance / demand
                break
            balance -= demand
            day += 1
    until_brew = day - lead - safety
    # Lead-time demand uses the real calendar profile, not its daily mean.
    window = lead + safety
    reorder = window // 7 * weekly + sum(profile[:window % 7])
    result = {
        "status": "brew_now" if until_brew <= 0 else "scheduled",
        "days_remaining": round(day, 2),
        "stockout_date": (today + timedelta(days=math.floor(day))).isoformat(),
        "brew_date": (today + timedelta(days=max(0, math.floor(until_brew)))).isoformat(),
        "reorder_ml": math.ceil(reorder),
        "projection_method": "weekday",
        "projection_capped": day >= 36500,
    }
    if receipts:
        result["assumes_scheduled_receipts"] = True
    return result


def daily_sales(db, tz, today):
    mappings = {r["variant_id"]: dict(r) for r in db.execute("SELECT * FROM product_mappings")}
    history = serving_history(db)
    sales = defaultdict(lambda: defaultdict(int))
    first = None
    for row in db.execute("SELECT payload FROM pos_records WHERE resource='receipts'"):
        receipt = json.loads(row[0])
        if receipt.get("cancelled_at") or receipt.get("receipt_type") != "SALE":
            continue
        try:
            instant = datetime.fromisoformat(timestamp(receipt.get("receipt_date") or receipt.get("created_at")))
            day = instant.astimezone(tz).date()
        except LoyverseError:
            continue
        if day >= today:
            continue
        first = day if first is None else min(first, day)
        for line in receipt.get("line_items", []):
            mapping = mappings.get(line.get("variant_id"))
            if not mapping or mapping["channel"] == "ignored":
                continue
            try:
                quantity = Decimal(str(line.get("quantity")))
                if not quantity.is_finite() or not 0 < quantity <= 1000000:
                    continue
                volume = int((quantity * serving_ml(mapping, history, instant)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
            except (InvalidOperation, ValueError):
                continue
            sales[(mapping["beer_id"], mapping["channel"])][day] += volume
    return sales, first


def eligible_days(db, beer_id, stock_type, sales, start, today, tz, *, dates=None):
    # Only explicit zero-count periods are known unavailable. Do not invent
    # historical stock levels. A positive physical count ends a zero period;
    # packaging also ends it. Unknown history remains flagged as such.
    changes = defaultdict(list)
    for row in db.execute("""SELECT occurred_at,kind,volume_ml FROM stock_events
        WHERE beer_id=? AND stock_type=? AND kind IN ('count','packaged') AND deleted_at IS NULL
        ORDER BY occurred_at,id""", (beer_id, stock_type)):
        day = datetime.fromisoformat(row["occurred_at"]).astimezone(tz).date()
        changes[day].append((row["kind"], row["volume_ml"]))
    unavailable = False
    values = []
    excluded = 0
    for day in sorted(d for d in changes if d < start):
        for kind, volume in changes[day]:
            unavailable = kind == "count" and volume == 0
    for offset in range((today - start).days):
        day = start + timedelta(days=offset)
        transitions = changes.get(day, [])
        partial = unavailable or any(kind == "count" and volume == 0 for kind, volume in transitions)
        for kind, volume in transitions:
            unavailable = kind == "count" and volume == 0
        if partial:
            excluded += 1
        else:
            values.append(sales.get(day, 0))
            if dates is not None:
                dates.append(day)
    return values, excluded


def project_profile(stock, model, lead, safety, today, receipts=()):
    profile = model["month_weekday_profile_ml"]
    if model["method"] == "historical_hybrid":
        return project_calendar(stock, lambda day: profile[day.month - 1][day.weekday()],
                                any(any(row) for row in profile), lead, safety, today,
                                receipts, method="historical_hybrid")
    return project_combined(stock, profile, lead, safety, today, receipts)


def channel_forecast(db, beer, channel, volumes, first, today, tz, monthly_rows, cutover=None):
    """Independent observed demand, not a separate physical stock balance."""
    if not volumes:
        return {"status": "no_observed_sales", "forecast": None}
    stock_type = "can" if channel == "can" and beer["can_inventory_mode"] != "on_demand" else "draft"
    start = max(first or today, min(volumes), today - timedelta(days=90), cutover or date.min)
    dates = []
    values, excluded = eligible_days(db, beer["id"], stock_type, volumes, start, today, tz, dates=dates)
    historical_channel = {"draft": "taproom", "distribution": "distribution_keg"}.get(channel)
    model = select_model(values, dates, today, monthly_rows=monthly_rows,
                         historical_channel=historical_channel)
    return {"status": "estimated" if model else "insufficient_history",
            "forecast": model, "excluded_stockout_days": excluded,
            "observed_volume_ml": sum(values)}


def depletion_trajectory(stock, model, today, receipts=(), *, horizon=180):
    """Bounded end-of-day physical balance; never resume after first stockout.

    Use the selected model's calendar profile. An existing zero/negative count
    is already depleted. Receipts arriving at an exact constant-rate
    depletion boundary cannot avert that first stockout (project_with_receipts).
    """
    if stock is None or model is None:
        return []
    balance = max(0, stock)
    arrivals = defaultdict(float)
    for receipt in receipts:
        arrivals[receipt["ready_date"]] += receipt["volume_ml"]
    combined = model.get("month_weekday_profile_ml")
    monthly = model.get("monthly_profile_ml")
    weekly = model.get("daily_profile_ml")
    points = []
    for offset in range(horizon):
        day = today + timedelta(days=offset)
        key = day.isoformat()
        if balance <= 0:
            points.append({"date": key, "opening_ml": 0, "arrival_ml": 0,
                           "demand_ml": 0, "closing_ml": 0, "stockout": True})
            break
        arrival = arrivals[key]
        demand = (combined[day.month-1][day.weekday()] if combined is not None else
                  monthly[day.month-1] if monthly is not None else
                  weekly[offset % 7] if weekly is not None else model["daily_ml"])
        opening = balance
        balance += arrival
        depleted = demand > 0 and balance <= demand
        balance = max(0, balance-demand)
        points.append({"date": key, "opening_ml": round(opening, 2),
                       "arrival_ml": round(arrival, 2), "demand_ml": round(demand, 2),
                       "closing_ml": round(balance, 2), "stockout": depleted})
        if depleted:
            break
    return points


def forecasts(db, *, now=None, tz=None, include_backtests=False):
    now = now or datetime.now(timezone.utc)
    tz = tz or ZoneInfo(os.environ.get("TZ", "America/Costa_Rica"))
    today = now.astimezone(tz).date()
    settings = read_forecast_settings(db)
    include_distribution = settings["include_keg_distribution"]
    snapshot = inventory_snapshot(db)
    history = receipt_history(db, now=now, tz=tz)
    sales, first = daily_sales(db, tz, today)
    monthly_rows = eligible_monthly_rows(db, now=now)
    beers = {r["id"]: dict(r) for r in db.execute("SELECT * FROM beers WHERE active=1")}
    result = []
    policies = {(p.beer_id,p.stock_type): p for p in safety_stock.read_policies(db)}
    watermark = snapshot["receipt_watermark"]
    try:
        stale = not watermark or now - datetime.fromisoformat(timestamp(watermark)) > timedelta(hours=24)
    except LoyverseError:
        stale = True
    for state in snapshot["stocks"]:
        beer = beers.get(state["beer_id"])
        if not beer:
            continue
        stock_type = state["stock_type"]
        shared = beer["can_inventory_mode"] == "on_demand"
        # Physical availability before a format reconciliation is not comparable.
        reconciled = db.execute("""SELECT MAX(occurred_at) FROM stock_events
            WHERE beer_id=? AND event_key LIKE 'reconciliation:%'""", (beer["id"],)).fetchone()[0]
        cutover = (datetime.fromisoformat(reconciled).astimezone(tz).date() + timedelta(days=1)
                   if reconciled else date.min)
        if stock_type == "can" and (shared or not beer["can_enabled"]):
            continue
        if stock_type == "draft" and not (beer["draft_enabled"] or shared):
            continue
        channels = ("can",) if stock_type == "can" else (
            (("draft", "distribution") if beer["draft_enabled"] else ()) + (("can",) if shared else ()))
        lead = beer["purchase_lead_days"] if beer["supply_type"] == "purchased" else beer["lead_days"]
        combined = defaultdict(float)
        channel_models = {}
        for channel in channels:
            factor = (10000 / (10000 - beer["loss_bps"]) if channel == "draft" else
                      10000 / (10000 - beer["can_loss_bps"]) if shared and channel == "can" else 1)
            volumes = {day: volume * factor for day, volume in sales[(beer["id"], channel)].items()}
            channel_models[channel] = channel_forecast(db, beer, channel, volumes, first, today, tz, monthly_rows, cutover)
            if channel == "distribution" and not include_distribution:
                continue
            for day, volume in volumes.items():
                combined[day] += volume
        # Avoid counting pre-introduction zeros as demand.
        start = max(first or today, min(combined, default=today), today - timedelta(days=90), cutover)
        dates = []
        values, excluded = eligible_days(db, beer["id"], stock_type, combined, start, today, tz, dates=dates)
        annual_history = []
        annual_start = max(first or today, min(combined, default=today), today - timedelta(days=1096), cutover)
        if include_backtests or (today - annual_start).days >= 730:
            annual_dates = []
            annual_values, _ = eligible_days(db, beer["id"], stock_type, combined, annual_start, today, tz, dates=annual_dates)
            annual_history = list(zip(annual_dates, annual_values))
        # The aggregate taproom profile is applicable only to draft-only demand.
        # Do not use distribution-can totals as a proxy for all packaged sales.
        historical_channel = 'taproom' if stock_type == 'draft' and not shared and (not include_distribution or not sales[(beer['id'], 'distribution')]) else None
        model = select_model(values, dates, today, annual_history=annual_history,
                             monthly_rows=monthly_rows, historical_channel=historical_channel)
        row = {"beer_id": beer["id"], "name": beer["name"], "stock_type": stock_type,
               "stock_ml": state["volume_ml"], "keg_ml": beer["keg_ml"], "can_ml": beer["can_ml"],
               "supply_type": beer["supply_type"], "shared_keg_inventory": shared,
               "history_start_after_reconciliation": cutover.isoformat() if reconciled else None,
               "excluded_stockout_days": excluded, "history_quality": "partial",
               "forecast": model, "channel_forecasts": channel_models, "status": "insufficient_history"}
        if include_backtests:
            row["horizon_backtests"] = evaluate_horizons(exclude_receipt_gaps(annual_history, history, today), today, state["volume_ml"])
        if model:
            if model["month_weekday_profile_ml"] is not None:
                row.update(project_profile(state["volume_ml"], model, lead, beer["safety_days"], today))
            elif model["monthly_profile_ml"] is not None:
                row.update(project_monthly(state["volume_ml"], model["monthly_profile_ml"], lead, beer["safety_days"], today))
            elif model["daily_profile_ml"] is not None:
                row.update(project_daily(state["volume_ml"], model["daily_profile_ml"], lead, beer["safety_days"], today))
            else:
                row.update(project(state["volume_ml"], model["daily_ml"], lead, beer["safety_days"], today))
        if stale or snapshot["unmapped_variants"] or snapshot["invalid_receipt_count"]:
            row["provisional"] = True
        else:
            row["provisional"] = False
        incoming = [dict(r) for r in db.execute("""SELECT id,ready_date,draft_ml,can_ml,status FROM batches
            WHERE beer_id=? AND status NOT IN (\'completed\',\'cancelled\') ORDER BY ready_date,id""", (beer["id"],))]
        row["scheduled_receipts"] = [{"batch_id": r["id"], "ready_date": r["ready_date"],
                                      "volume_ml": r[stock_type + "_ml"], "status": r["status"]}
                                     for r in incoming if r[stock_type + "_ml"] > 0]
        if model:
            if model["month_weekday_profile_ml"] is not None:
                row["with_scheduled_supply"] = project_profile(state["volume_ml"], model,
                    lead, beer["safety_days"], today, row["scheduled_receipts"])
            elif model["monthly_profile_ml"] is not None:
                row["with_scheduled_supply"] = project_monthly(state["volume_ml"], model["monthly_profile_ml"],
                    lead, beer["safety_days"], today, row["scheduled_receipts"])
            elif model["daily_profile_ml"] is not None:
                row["with_scheduled_supply"] = project_daily(state["volume_ml"], model["daily_profile_ml"],
                    lead, beer["safety_days"], today, row["scheduled_receipts"])
            else:
                row["with_scheduled_supply"] = project_with_receipts(state["volume_ml"], model["daily_ml"],
                    lead, beer["safety_days"], today, row["scheduled_receipts"])
        row["historical_demand"] = [{"date": day.isoformat(), "volume_ml": round(volume, 2)}
                                    for day, volume in zip(dates, values)]
        if policy := policies.get((beer["id"], stock_type)):
            row["configured_safety_stock"] = safety_stock.preview(row, lead, today, policy)
        row["depletion_trajectory"] = depletion_trajectory(state["volume_ml"], model, today)
        row["conditional_trajectory"] = depletion_trajectory(state["volume_ml"], model, today, row["scheduled_receipts"])
        result.append(row)
    return {"settings": settings, "as_of": today.isoformat(), "stale_sales": stale, "receipt_history": history, "unmapped_variants": snapshot["unmapped_variants"],
            "invalid_receipt_count": snapshot["invalid_receipt_count"], "forecasts": result}


class ForecastSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    include_keg_distribution: StrictBool


def read_forecast_settings(db):
    return {"include_keg_distribution": bool(db.execute(
        "SELECT include_keg_distribution FROM forecast_settings WHERE id=1").fetchone()[0])}


def forecast_router(database):
    router = APIRouter(prefix="/api")

    @router.get("/forecast/settings")
    def get_settings():
        with connection(database) as db:
            return read_forecast_settings(db)

    @router.put("/forecast/settings")
    def update_settings(settings: ForecastSettings):
        with connection(database) as db:
            db.execute("UPDATE forecast_settings SET include_keg_distribution=? WHERE id=1",
                       (settings.include_keg_distribution,))
        return settings.model_dump()

    @router.get("/forecasts")
    def get_forecasts():
        with connection(database) as db:
            db.execute("BEGIN")
            return forecasts(db)

    @router.get("/forecast/safety-stock/policies")
    def list_safety_stock_policies():
        with connection(database) as db:
            return safety_stock.read_policies(db)

    @router.put("/forecast/safety-stock/policies")
    def save_safety_stock_policy(policy: safety_stock.PolicyPreview):
        with connection(database) as db:
            db.execute("BEGIN IMMEDIATE")
            safety_stock.save_policy(db, policy)
            return policy

    @router.delete("/forecast/safety-stock/policies/{beer_id}/{stock_type}")
    def delete_safety_stock_policy(beer_id: int, stock_type: Literal["draft","can"]):
        with connection(database) as db:
            db.execute("DELETE FROM safety_stock_policies WHERE beer_id=? AND stock_type=?", (beer_id,stock_type))
            return {"removed": True}

    @router.post("/forecast/safety-stock/preview")
    def preview_safety_stock(policy: safety_stock.PolicyPreview):
        with connection(database) as db:
            db.execute("BEGIN")
            result = forecasts(db)
            row = next((row for row in result["forecasts"] if
                        row["beer_id"] == policy.beer_id and row["stock_type"] == policy.stock_type), None)
            if row is None:
                raise HTTPException(404, "Active beer stock pool not found")
            beer = db.execute("SELECT lead_days,purchase_lead_days FROM beers WHERE id=?", (policy.beer_id,)).fetchone()
            lead = beer["purchase_lead_days"] if row["supply_type"] == "purchased" else beer["lead_days"]
            return safety_stock.preview(row, lead, date.fromisoformat(result["as_of"]), policy)

    @router.get("/forecast/backtests")
    def get_backtests():
        with connection(database) as db:
            db.execute("BEGIN")
            result = forecasts(db, include_backtests=True)
            return {"as_of": result["as_of"], "stale_sales": result["stale_sales"],
                    "scope": "physical_pool_daily_demand",
                    "validation": "non_overlapping_calendar_windows",
                    "forecasts": [{"beer_id": row["beer_id"], "stock_type": row["stock_type"],
                                   "provisional": row["provisional"],
                                   "history_quality": row["history_quality"],
                                   "horizons": row["horizon_backtests"]}
                                  for row in result["forecasts"]]}

    return router
