# Actual receipt serving volumes and historical reporting

POS monthly observations now expose `receipt_serving_volume`. Its per-channel
`actual_sales_ml` and `actual_refunds_ml` use the variant's configured volume
on the local receipt date (including effective-dated serving history). Refund
volume is a financial observation, not evidence that beer returned to stock.
The configured default is used before the earliest dated override. Missing or
invalid lines are excluded and remain in the observation's quality counters.

The existing package-equivalent monthly quantities, imported historical
aggregates, and verification fingerprint are unchanged. Those totals have a
separate reporting basis and must not be confused with the receipt breakdown.
Legacy verification is not independent verification of the new breakdown.
