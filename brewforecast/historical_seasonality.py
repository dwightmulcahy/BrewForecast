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
    """Fit only completed years with all twelve months and positive annual sales.

    Daily rates remove month-length effects. Normalize each year's rates
    before combining via median to avoid confusing growth with seasonality.
    At least two complete years are required. Missing months are not zeros.
    """
    quantity, volume = CHANNELS[channel]
    years = defaultdict(dict)
    for row in rows:
        day = date.fromisoformat(row["month"])
        if day >= as_of.replace(day=1) or day.year >= as_of.year:
            continue
        years[day.year][day.month] = row[quantity] * row[volume] / monthrange(day.year, day.month)[1]
    profiles = {}
    for year, months in sorted(years.items()):
        if len(months) != 12:
            continue
        baseline = mean(months.values())
        if baseline > 0:
            profiles[year] = [months[m] / baseline for m in range(1, 13)]
    result = {"channel": channel, "years": list(profiles), "factors": None,
              "method": "median_year_normalized_daily_rate", "status": "insufficient_history"}
    if len(profiles) < 2:
        return result
    factors = [median(p[i] for p in profiles.values()) for i in range(12)]
    scale = mean(factors)
    if scale <= 0:
        result["status"] = "insufficient_recurring_demand"
        return result
    result.update(status="available", factors=[factor / scale for factor in factors])
    return result


def historical_profiles(db, as_of):
    rows = eligible_monthly_rows(db)
    return {channel: seasonal_factors(rows, as_of, channel) for channel in CHANNELS}
