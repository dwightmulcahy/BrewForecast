"""Evaluate aggregate monthly forecasts without pretending to have daily history."""
from calendar import monthrange
from datetime import date
from statistics import mean

from brewforecast.historical_seasonality import CHANNELS, seasonal_factors
from brewforecast.pos_monthly_history import eligible_monthly_rows


def metrics(actual, predicted):
    errors = [p - a for a, p in zip(actual, predicted)]
    total = sum(actual)
    return {"observations": len(errors),
            "mae_ml": mean(abs(e) for e in errors),
            "bias_ml": mean(errors),
            "wape_pct": 100 * sum(abs(e) for e in errors) / total if total else None}


def evaluate_channel(rows, as_of, channel):
    quantity, size = CHANNELS[channel]
    ordered = sorted((date.fromisoformat(row["month"]), row[quantity] * row[size])
                     for row in rows if date.fromisoformat(row["month"]) < as_of.replace(day=1))
    actual, flat, seasonal = [], [], []
    targets = []
    for index, (target, volume) in enumerate(ordered):
        previous = ordered[max(0, index - 3):index]
        if len(previous) != 3:
            continue
        # Require consecutive preceding months, not three arbitrary observations.
        serial = target.year * 12 + target.month
        if [d.year * 12 + d.month for d, _ in previous] != list(range(serial - 3, serial)):
            continue
        factors = seasonal_factors(rows, target, channel)["factors"]
        if factors is None:
            continue
        factors = [(1 + f) / 2 for f in factors]
        days = monthrange(target.year, target.month)[1]
        rates = [v / monthrange(d.year, d.month)[1] for d, v in previous]
        baseline = mean(rates)
        adjusted = mean(r / factors[d.month - 1] for (d, _), r in zip(previous, rates))
        actual.append(volume)
        flat.append(baseline * days)
        seasonal.append(adjusted * factors[target.month - 1] * days)
        targets.append(target.isoformat())
    result = {"channel": channel, "months": targets, "status": "insufficient_history",
              "models": None, "preferred_model": None, "series": []}
    if len(actual) < 3:
        return result
    models = {"recent_daily_rate": metrics(actual, flat),
              "historical_seasonal": metrics(actual, seasonal)}
    result.update(status="available", models=models,
                  series=[{"month": m, "actual_ml": a, "recent_daily_rate_ml": p,
                           "historical_seasonal_ml": q}
                          for m, a, p, q in zip(targets, actual, flat, seasonal)],
                  preferred_model=min(models, key=lambda k: models[k]["mae_ml"]))
    return result


def historical_backtest(db, as_of):
    rows = eligible_monthly_rows(db)
    return {channel: evaluate_channel(rows, as_of, channel) for channel in CHANNELS}
