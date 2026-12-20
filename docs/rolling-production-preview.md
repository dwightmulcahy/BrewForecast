# Rolling production preview

An authenticated POST to /api/production/plan-preview with the normal
write-protection header simulates up to 50 requested batches against existing
active reservations, without creating batches or changing inventory.

Each request uses the slot-preview fields plus request_id (unique) and
priority (1 highest, 5 lowest). The preview orders by priority, latest ready
date and request ID. Earlier proposals reserve equipment in memory before
subsequent requests are evaluated. Optional brewing_weekdays (Monday=0),
cleaning_days (calendar days after each reservation), and outages (equipment_id,
start, end inclusive) restrict candidate slots. Outages conflicting with
existing reservations are flagged; existing commitments are not moved.

Infeasible requests carry a reason and, where applicable, constrained equipment
kinds. This deterministic insertion heuristic is not a globally optimal
scheduler. Operators supply demand priority and volume; the endpoint does not
derive them from POS forecasts or wholesale orders. Scenario constraints are
not persisted, and individual batch acceptance through the existing endpoint
revalidates operational reservations but not the transient scenario constraints.
