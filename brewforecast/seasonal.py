"""Conservative annual seasonality; no external tourism multipliers."""
from collections import defaultdict
from datetime import timedelta
import math
from statistics import mean


def monthly_profile(history, as_of):
    """Equal-weight the last two sufficiently observed completed annual cycles.

    Require two distinct completed year-months with >=20 eligible days for
    every calendar month. Never learn from the partial target month or future.
    """
    buckets = defaultdict(list)
    for day, volume in history:
        if day < as_of.replace(day=1):
            buckets[(day.year, day.month)].append(volume)
    profile = []
    for month in range(1, 13):
        years = sorted((year for year, m in buckets
                        if m == month and len(buckets[(year, m)]) >= 20), reverse=True)
        if len(years) < 2:
            return None
        profile.append(mean(mean(buckets[(year, month)]) for year in years[:2]))
    return profile


def seasonal_candidate(history, targets, today):
    profile = monthly_profile(history, today)
    if profile is None:
        return None
    errors = []
    for day, actual in targets:
        prior = monthly_profile(history, day)
        if prior is None:
            return None
        errors.append(abs(prior[day.month - 1] - actual))
    return profile, mean(errors)


def project_monthly(stock, profile, lead, safety, today, receipts=()):
    """Use calendar months, including year and leap-day transitions."""
    if stock is None:
        return {"status": "missing_count"}
    if not any(profile):
        return {"status": "no_observed_demand"}
    arrivals = defaultdict(float)
    for receipt in receipts:
        arrivals[receipt["ready_date"]] += receipt["volume_ml"]
    balance = max(0, stock)
    days = 0
    if balance > 0:
        for offset in range(36500):
            day = today + timedelta(days=offset)
            balance += arrivals[day.isoformat()]
            demand = profile[day.month - 1]
            if demand > 0 and balance <= demand:
                days = offset + balance / demand
                break
            balance -= demand
        else:
            days = 36500
    until_brew = days - lead - safety
    reorder = sum(profile[(today + timedelta(days=i)).month - 1]
                  for i in range(lead + safety))
    result = {
        "status": "brew_now" if until_brew <= 0 else "scheduled",
        "days_remaining": round(days, 2),
        "stockout_date": (today + timedelta(days=math.floor(days))).isoformat(),
        "brew_date": (today + timedelta(days=max(0, math.floor(until_brew)))).isoformat(),
        "reorder_ml": math.ceil(reorder),
        "projection_method": "annual_seasonal",
        "projection_capped": days >= 36500,
    }
    if receipts:
        result["assumes_scheduled_receipts"] = True
    return result
