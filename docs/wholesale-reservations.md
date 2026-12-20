# Durable wholesale reservations (opt-in)

The existing v1 and v2 projection endpoints remain read-only, caller-snapshot
contracts. Clients using persistent holds must use the reservation preview,
not the old ATP result.

All three POST endpoints require the same wholesale bearer token and
X-BrewForecast-Request header as v2.

- /api/v2/wholesale/reservations: accepts an event (v2 reserved, no receipt)
  and commitments (a complete caller snapshot object). Creates the hold only
  if its physical pool has sufficient fresh stock after all persisted holds
  and caller commitments. Expiry must be within 30 days. The event ID is an
  immutable idempotency key; an identical retry returns the current report.
- /api/v2/wholesale/reservations/preview: accepts the complete caller snapshot.
  Combines persistent and supplied demand by event ID; mismatched identity
  fields reject the request. A matching live hold and commitment count once.
  An expired/cancelled hold does not erase an outstanding caller commitment.
- /api/v2/wholesale/reservations/transition: accepts event_id, action
  (cancel or fulfill), and receipt (required only for fulfillment).
  Fulfillment requires a verified uncancelled POS sale with sufficient
  aggregate quantity for all claims. Terminal actions can be retried
  identically but cannot be rewritten. Expiry is evaluated at read time;
  IDs cannot be reused after expiry. Fulfillment is whole-reservation only.

The SQLite transaction serializes concurrent reservation writes. Unknown,
stale or unreconciled stock blocks new reservations. A corrected/cancelled
receipt flags reconciliation and suppresses ATP. Holds never change physical
inventory, and future production is not included in promiseable volume.
The caller must still transmit all non-reservation commitments; this is not
a replacement for BrewCRM's sales ledger. The existing v2 API and CRM
default dashboard are unchanged; a dedicated CRM reservation workflow is
still required to use these endpoints.
