# Production scenario comparison

Authenticated POST /api/production/scenario-comparison accepts one baseline
and one to three named alternatives; each uses the plan-preview contract.
Each evaluates the same read-only database snapshot independently. No
hypothetical reservations, outages or proposed batches persist. The report
includes requested/scheduled/unscheduled packaged milliliters, differences
from baseline, bottleneck request counts and individual schedule proposals.
The counts are not equipment utilization rates. Scheduled volume is feasible
for the supplied requests under the insertion heuristic, not sustainable
annual capacity or a guarantee of actual yield.

Represent a new order or changed demand, lead time, cleaning constraints and
equipment outage through alternative plans. Equipment addition scenarios and
forecast-driven capacity estimates are not modeled by this endpoint.
