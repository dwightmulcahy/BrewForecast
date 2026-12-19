"""Evaluate aggregate monthly forecasts without pretending to have daily history."""
from calendar import monthrange
from datetime import date
from statistics import mean
from math import sqrt

from brewforecast.historical_seasonality import CHANNELS, seasonal_factors
from brewforecast.pos_monthly_history import eligible_monthly_rows


def metrics(actual, predicted, scales=None):
    errors = [p - a for a, p in zip(actual, predicted)]
    total = sum(actual)
    # All origins must have a defined positive training-only naive scale.
    mase = (mean(abs(error) / scale for error, scale in zip(errors, scales))
            if scales is not None and all(scale > 0 for scale in scales) else None)
    return {"observations": len(errors),
            "mae_ml": mean(abs(e) for e in errors),
            "rmse_ml": sqrt(mean(e ** 2 for e in errors)),
            "mase": mase,
            "bias_ml": mean(errors),
            "wape_pct": 100 * sum(abs(e) for e in errors) / total if total else None}


def evaluate_channel(rows, as_of, channel):
    quantity, size = CHANNELS[channel]
    ordered = sorted((date.fromisoformat(row["month"]), row[quantity] * row[size])
                     for row in rows if date.fromisoformat(row["month"]) < as_of.replace(day=1))
    actual, flat, seasonal = [], [], []
    targets, scales = [], []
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
        # One-month naive scaling uses only adjacent months before this origin.
        # The three consecutive preceding months guarantee at least two pairs.
        training = ordered[:index]
        scales.append(mean(abs(v - u) for (a, u), (b, v) in zip(training, training[1:])
                           if b.year * 12 + b.month == a.year * 12 + a.month + 1))
    result = {"channel": channel, "months": targets, "status": "insufficient_history",
              "models": None, "preferred_model": None, "series": []}
    if len(actual) < 3:
        return result
    models = {"recent_daily_rate": metrics(actual, flat, scales),
              "historical_seasonal": metrics(actual, seasonal, scales)}
    result.update(status="available", models=models,
                  series=[{"month": m, "actual_ml": a, "recent_daily_rate_ml": p,
                           "historical_seasonal_ml": q, "naive_scale_ml": scale}
                          for m, a, p, q, scale in zip(targets, actual, flat, seasonal, scales)],
                  preferred_model=min(models, key=lambda k: models[k]["mae_ml"]))
    return result


def historical_backtest(db, as_of):
    rows = eligible_monthly_rows(db)
    return {channel: evaluate_channel(rows, as_of, channel) for channel in CHANNELS}
