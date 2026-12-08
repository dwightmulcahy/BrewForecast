"""Seasonal factors from aggregate monthly sales, independent of POS inventory."""
from calendar import monthrange
from collections import defaultdict
from datetime import date
from statistics import mean, median

from brewforecast.pos_monthly_history import eligible_monthly_rows

CHANNELS = {
    "taproom": ("taproom_pints", "pint_ml"),
    "distribution_keg": ("distribution_kegs", "keg_ml"),
    "distribution_can": ("distribution_cans", "can_ml"),
}


def seasonal_factors(rows, as_of, channel):
    """Fit completed months using two complete positive years as anchors.

    Normalize daily rates within complete years, then estimate the annual
    baseline of each incomplete year from its matching anchor months.
    Missing months never contribute zero; the cutoff excludes the target
    month and all future months, including during rolling backtests.
    """
    quantity, volume = CHANNELS[channel]
    years = defaultdict(dict)
    for row in rows:
        day = date.fromisoformat(row["month"])
        if day >= as_of.replace(day=1):
            continue
        years[day.year][day.month] = row[quantity] * row[volume] / monthrange(day.year, day.month)[1]
    profiles = {}
    for year, months in sorted(years.items()):
        if len(months) != 12:
            continue
        baseline = mean(months.values())
        if baseline > 0:
            profiles[year] = {m: months[m] / baseline for m in range(1, 13)}
    anchors = sorted(profiles)
    result = {"channel": channel, "years": anchors, "anchor_years": anchors,
              "month_years": [anchors.copy() for _ in range(12)], "factors": None,
              "method": "median_matched_month_normalized_daily_rate",
              "status": "insufficient_history"}
    if len(anchors) < 2:
        return result
    reference = {m: median(p[m] for p in profiles.values()) for m in range(1, 13)}
    if mean(reference.values()) <= 0:
        result["status"] = "insufficient_recurring_demand"
        return result
    for year, months in sorted(years.items()):
        if year in profiles or len(months) == 12 or len(months) < 3:
            continue
        # A minimum of three observed months limits single-month normalization.
        # Match the same calendar months; never divide by absent or zero sales.
        expected = sum(reference[m] for m in months)
        observed = sum(months.values())
        if expected > 0 and observed > 0:
            baseline = observed / expected
            profiles[year] = {m: rate / baseline for m, rate in months.items()}
    month_years = [sorted(y for y, p in profiles.items() if m in p) for m in range(1, 13)]
    factors = [median(profiles[y][m] for y in month_years[m-1]) for m in range(1, 13)]
    scale = mean(factors)
    result.update(status="available", years=sorted(profiles), month_years=month_years,
                  factors=[factor / scale for factor in factors])
    return result


def historical_profiles(db, as_of):
    rows = eligible_monthly_rows(db)
    return {channel: seasonal_factors(rows, as_of, channel) for channel in CHANNELS}
