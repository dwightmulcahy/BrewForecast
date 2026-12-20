"""Calendar-horizon diagnostics using strictly earlier eligible observations."""
from datetime import date, timedelta
from math import ceil, sqrt
from statistics import mean

HORIZONS = (7, 14, 30, 60, 90, 180)
METHODS = ("recent_daily_rate", "weighted", "exponential")


def predictions(values, horizon):
    rate = mean(values[-30:])
    weighted = sum(weight * mean(values[-window:])
                   for weight, window in ((.5, 7), (.35, 30), (.15, 90)))
    exponential = values[0]
    for value in values[1:]:
        exponential = .2 * value + .8 * exponential
    return {method: value * horizon for method, value in zip(METHODS, (rate, weighted, exponential))}


def summarize(pairs):
    errors = [predicted - actual for actual, predicted in pairs]
    total = sum(actual for actual, _ in pairs)
    return {"mae_ml": mean(abs(error) for error in errors),
            "rmse_ml": sqrt(mean(error ** 2 for error in errors)),
            "bias_ml": mean(errors),
            "wape_pct": 100 * sum(abs(error) for error in errors) / total if total else None}


def exclude_receipt_gaps(history, diagnostics, as_of):
    """Treat documented long gaps as unknown, not zero-demand observations."""
    gaps = [(date.fromisoformat(gap["start"]), date.fromisoformat(gap["end"]))
            for gap in diagnostics["receipt_free_gaps"]]
    if (diagnostics["trailing_receipt_free_days"] or 0) >= 7:
        gaps.append((date.fromisoformat(diagnostics["last_receipt_day"]) + timedelta(days=1),
                     as_of - timedelta(days=1)))
    return [(day, value) for day, value in history if not any(left <= day <= right for left, right in gaps)]


MIN_RESIDUALS = 10


def demand_samples(point, residuals):
    return sorted(max(0, point + error) for error in residuals)


def scenarios(samples):
    return {label: samples[ceil(probability * len(samples)) - 1]
            for label, probability in (("p10_ml", .1), ("p50_ml", .5), ("p90_ml", .9))}


def empirical_uncertainty(windows, training, horizon, stock_ml):
    """Baseline error scenarios, with sequential held-out interval evaluation.

    Residuals from earlier non-overlapping windows alone determine each
    historical interval. No model selection uses the evaluated targets.
    """
    residuals = []
    assessed = covered = 0
    for row in windows:
        point = row["predictions_ml"]["recent_daily_rate"]
        actual = row["actual_ml"]
        if len(residuals) >= MIN_RESIDUALS:
            band = scenarios(demand_samples(point, residuals))
            assessed += 1
            covered += int(band["p10_ml"] <= actual <= band["p90_ml"])
        residuals.append(actual - point)
    result = {"status": "insufficient_history", "method": "recent_rate_empirical_residuals",
              "residual_windows": len(residuals), "minimum_residual_windows": MIN_RESIDUALS,
              "coverage_windows": assessed, "observed_interval_coverage_pct": 100 * covered / assessed if assessed else None,
              "scenarios": None, "stock_pressure_pct": None}
    if len(training) >= 14 and len(residuals) >= MIN_RESIDUALS:
        samples = demand_samples(predictions(training, horizon)["recent_daily_rate"], residuals)
        result.update(status="qualified_empirical", scenarios=scenarios(samples),
                      stock_pressure_pct=100 * sum(sample > 0 and sample >= stock_ml for sample in samples) / len(samples)
                      if stock_ml is not None else None)
    return result


def evaluate_horizons(history, as_of, stock_ml=None):
    """Evaluate non-overlapping complete windows ending before as_of.

    Missing or censored days invalidate a target window. Training uses only
    eligible observations in the 90 preceding calendar days; at least 14
    observations are required. No learned model is fit to a target.
    """
    observations = {day: value for day, value in history if day < as_of}
    start = min(observations, default=as_of)
    current_training = [observations[day] for i in range(90, 0, -1)
                        if (day := as_of - timedelta(days=i)) in observations]
    results = {}
    for horizon in HORIZONS:
        end = as_of
        windows = []
        while end - timedelta(days=horizon) >= start:
            origin = end - timedelta(days=horizon)
            target = [origin + timedelta(days=i) for i in range(horizon)]
            training = [observations[day] for i in range(90, 0, -1)
                        if (day := origin - timedelta(days=i)) in observations]
            if len(training) >= 14 and all(day in observations for day in target):
                actual = sum(observations[day] for day in target)
                windows.append({"origin": origin.isoformat(), "end_exclusive": end.isoformat(),
                                "training_days": len(training), "actual_ml": actual,
                                "predictions_ml": predictions(training, horizon)})
            end = origin
        windows.reverse()
        models = None
        preferred = None
        if len(windows) >= 3:
            models = {method: summarize([(row["actual_ml"], row["predictions_ml"][method])
                                         for row in windows]) for method in METHODS}
            preferred = min(METHODS, key=lambda method: models[method]["mae_ml"])
        results[str(horizon)] = {"status": "available" if models else "insufficient_history",
                                 "evaluation_windows": len(windows), "models": models,
                                 "preferred_model": preferred, "windows": windows,
                                 "uncertainty": empirical_uncertainty(windows, current_training, horizon, stock_ml)}
    return results
