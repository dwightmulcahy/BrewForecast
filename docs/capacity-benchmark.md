# Capacity and expansion benchmark

POST /api/production/capacity-benchmark is an authenticated read-only
comparison of one fixed recipe/batch volume over the requested planning
window (maximum 365 days between endpoints). Supply a slot-preview request
as slot, optional hypothetical equipment additions (kind and capacity_ml),
outages, brewing weekdays, and cleaning_days.

The theoretical upper bound relaxes sequencing, weekdays, cleaning, outages,
and existing vessel reservations. For each stage, eligible equipment count
times floor(window calendar days / inclusive occupied stage days) is the
upper batch count; the minimum is the binding upper bound.

The feasible benchmark repeatedly inserts the earliest feasible non-conflicting
batch against current active reservations, outages, cleaning and weekdays.
It is a constructive lower bound, not a globally optimal or guaranteed
sustainable throughput. A maximum 100 proposals are generated per scenario;
search_capped indicates that additional proposals remain possible.
No demand mix, yield uncertainty, maintenance beyond supplied outages, labor,
or commercial demand is inferred. The report supplies baseline and expansion
results and volume deltas. Hypothetical equipment is assigned negative IDs
which cannot be committed to the operational schedule. No equipment,
production batch or inventory record is created by the benchmark.
