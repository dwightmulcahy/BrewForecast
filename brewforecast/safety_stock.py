"""Explainable advisory safety stock calculations, independent of physical stock."""
from datetime import timedelta
from math import ceil, sqrt
from statistics import NormalDist, stdev
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from brewforecast.inventory import validate_physical_pool


class PolicyPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    beer_id: int = Field(gt=0)
    stock_type: Literal["draft", "can"]
    policy: Literal["fixed", "days", "variability"]
    fixed_ml: int = Field(default=0, ge=0, le=100000000)
    coverage_days: int = Field(default=7, ge=0, le=365)
    service_level: float = Field(default=.95, ge=.5, le=.999)
    lead_time_std_days: float = Field(default=0, ge=0, le=365)
    seasonal_multiplier: float = Field(default=1, ge=0, le=5)


def read_policies(db):
    return [PolicyPreview.model_validate_json(row["policy_json"]) for row in db.execute(
        "SELECT policy_json FROM safety_stock_policies ORDER BY beer_id,stock_type")]


def save_policy(db, policy):
    validate_physical_pool(db, policy.beer_id, policy.stock_type)
    db.execute("""INSERT INTO safety_stock_policies(beer_id,stock_type,policy_json)
        VALUES (?,?,?) ON CONFLICT(beer_id,stock_type) DO UPDATE SET policy_json=excluded.policy_json""",
        (policy.beer_id, policy.stock_type, policy.model_dump_json()))


def demand_for(model, as_of, offset):
    day = as_of + timedelta(days=offset)
    if model["month_weekday_profile_ml"] is not None:
        return model["month_weekday_profile_ml"][day.month - 1][day.weekday()]
    if model["monthly_profile_ml"] is not None:
        return model["monthly_profile_ml"][day.month - 1]
    if model["daily_profile_ml"] is not None:
        return model["daily_profile_ml"][offset % 7]
    return model["daily_ml"]


def preview(row, lead, as_of, policy):
    """Use the selected demand profile and a stated, non-calibrated buffer policy."""
    model = row["forecast"]
    if model is None:
        return {"status":"insufficient_history","policy":policy.policy}
    expected = sum(demand_for(model, as_of, offset) for offset in range(lead))
    if policy.policy == "fixed":
        buffer = policy.fixed_ml
        explanation = "Configured fixed minimum physical volume"
    elif policy.policy == "days":
        buffer = sum(demand_for(model, as_of, offset)
                     for offset in range(lead, lead + policy.coverage_days))
        explanation = "Expected demand during additional coverage days after lead time"
    else:
        values = [day["volume_ml"] for day in row["historical_demand"]]
        if len(values) < 28:
            return {"status":"insufficient_variability_history","policy":policy.policy,
                    "observed_days":len(values),"minimum_days":28}
        deviation = stdev(values)
        mean_daily = expected / lead if lead else model["daily_ml"]
        # Independent demand and lead-time uncertainty approximation.
        buffer = NormalDist().inv_cdf(policy.service_level) * sqrt(
            lead * deviation ** 2 + mean_daily ** 2 * policy.lead_time_std_days ** 2)
        explanation = "Normal approximation using sample demand variability and configured lead-time variability; not calibrated"
    safety = ceil(buffer * policy.seasonal_multiplier)
    point = ceil(expected + buffer * policy.seasonal_multiplier)
    stock = row["stock_ml"]
    return {"status":"advisory" if stock is not None else "missing_count",
            "policy":policy.policy,"lead_days":lead,"as_of":as_of.isoformat(),
            "expected_lead_demand_ml":ceil(expected),"safety_stock_ml":safety,
            "reorder_point_ml":point,"physical_stock_ml":stock,
            "at_or_below_trigger":stock <= point if stock is not None else None,
            "action":"order" if row["supply_type"] == "purchased" else "brew",
            "provisional":row["provisional"],
            "explanation":explanation}
