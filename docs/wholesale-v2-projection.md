# Wholesale projection v2

POST /api/v2/wholesale/projection requires the configured wholesale bearer
token and X-BrewForecast-Request: 1, as v1 does. v1 remains unchanged.

Send a complete caller-owned snapshot of up to 1,000 uniquely identified
events using the v1 fields plus:

- delivery_date: canonical YYYY-MM-DD in brewery-local time.
- state: potential, committed, reserved, fulfilled or cancelled.
- expires_at: timezone-qualified ISO datetime, required for reserved.
- probability_pct: integer 0–100 for anticipated potential demand.

The current projection resolves serving sizes at delivery date, maps internal
cans on demand to the shared keg pool, and distinguishes commercial volume
from physical depletion accounting for configured shared-pool draft/can loss.
Identical event IDs deduplicate; conflicting duplicates are rejected. A
receipt is matched only if it is a valid uncancelled SALE with sufficiently
large aggregate quantity for all events claiming its variant. Unmatched
fulfillment or receipt references are flagged for review. A financial refund
does not imply physical restocking.

ATP is conservative: known physical stock less all unfulfilled committed or
unexpired reserved volume, floored at zero. Potential demand is separately
weighted; future production is listed, not promised. ATP is null if the
receipt watermark is missing, invalid, older than 24 hours, more than five
minutes in the future, or receipt integrity is unresolved. It is also null
for unknown physical counts.

This is stateless caller-snapshot projection, not a durable reservation
service. BrewCRM must transmit the complete authoritative snapshot including
cancellations and must not treat the result as a delivery guarantee. The
endpoint does not create orders, stock events or duplicate POS sales.
