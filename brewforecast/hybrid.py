"""Borrow aggregate seasonality, but learn beer-specific demand from POS only."""
from datetime import timedelta
from statistics import mean

from brewforecast.historical_seasonality import seasonal_factors


def hybrid_profile(history, monthly_rows, as_of, channel):
    factors = seasonal_factors(monthly_rows, as_of, channel)["factors"]
    if factors is None:
        return None
    # Shrink seasonal factors toward neutral; zeros in aggregate history
    # are not evidence that an individual beer cannot sell in that month.
    factors = [(1 + value) / 2 for value in factors]
    recent = [(day, volume / factors[day.month - 1])
              for day, volume in history if as_of - timedelta(days=56) <= day < as_of]
    if len(recent) < 28:
        return None
    weekdays = [[volume for day, volume in recent if day.weekday() == w] for w in range(7)]
    if any(len(values) < 3 for values in weekdays):
        return None
    baseline = mean(volume for _, volume in recent)
    if baseline <= 0:
        return None
    # Shrink small weekday samples toward the overall beer-specific mean.
    rates = [(sum(values) + 3 * baseline) / (len(values) + 3) for values in weekdays]
    return [[factor * rate for rate in rates] for factor in factors]


def hybrid_candidate(history, monthly_rows, targets, today, channel):
    profile = hybrid_profile(history, monthly_rows, today, channel)
    if profile is None or not targets:
        return None
    errors = []
    for day, actual in targets:
        prior = hybrid_profile(history, monthly_rows, day, channel)
        if prior is None:
            return None
        errors.append(abs(prior[day.month - 1][day.weekday()] - actual))
    return profile, mean(errors)
