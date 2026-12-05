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
    return project_calendar(stock, lambda day: profile[day.month - 1], any(profile), lead, safety, today, receipts, method="annual_seasonal")


def project_calendar(stock, demand_for, positive, lead, safety, today, receipts=(), *, method):
    """Calendar-based depletion, stopping at the first unavailable stock."""
    if stock is None:
        return {"status": "missing_count"}
    if not positive:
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
            demand = demand_for(day)
            if demand > 0 and balance <= demand:
                days = offset + balance / demand
                break
            balance -= demand
        else:
            days = 36500
    until_brew = days - lead - safety
    reorder = sum(demand_for(today + timedelta(days=i))
                  for i in range(lead + safety))
    result = {
        "status": "brew_now" if until_brew <= 0 else "scheduled",
        "days_remaining": round(days, 2),
        "stockout_date": (today + timedelta(days=math.floor(days))).isoformat(),
        "brew_date": (today + timedelta(days=max(0, math.floor(until_brew)))).isoformat(),
        "reorder_ml": math.ceil(reorder),
        "projection_method": method,
        "projection_capped": days >= 36500,
    }
    if receipts:
        result["assumes_scheduled_receipts"] = True
    return result


def combined_profile(history, as_of):
    """Learn independent calendar-month and within-month weekday patterns.

    Require two completed observed year-months per month, and at least two
    observations of every weekday in each selected year-month. Equal-weight
    years to prevent a longer month dominating the estimate.
    """
    buckets = defaultdict(lambda: defaultdict(list))
    for day, volume in history:
        if day < as_of.replace(day=1):
            buckets[(day.year, day.month)][day.weekday()].append(volume)
    result = []
    for month in range(1, 13):
        years = sorted((year for year, m in buckets if m == month
                        and sum(map(len, buckets[(year, m)].values())) >= 20
                        and all(len(buckets[(year, m)].get(w, ())) >= 2 for w in range(7))), reverse=True)
        if len(years) < 2:
            return None
        result.append([mean(mean(buckets[(year, month)][w]) for year in years[:2]) for w in range(7)])
    return result


def combined_candidate(history, targets, today):
    profile = combined_profile(history, today)
    if profile is None:
        return None
    errors = []
    for day, actual in targets:
        prior = combined_profile(history, day)
        if prior is None:
            return None
        errors.append(abs(prior[day.month - 1][day.weekday()] - actual))
    return profile, mean(errors)


def project_combined(stock, profile, lead, safety, today, receipts=()):
    return project_calendar(stock, lambda day: profile[day.month - 1][day.weekday()],
                            any(any(row) for row in profile), lead, safety, today,
                            receipts, method="annual_weekday")
