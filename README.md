# BrewForecast

[![CI](https://github.com/dwightmulcahy/BrewForecast/actions/workflows/ci.yml/badge.svg)](https://github.com/dwightmulcahy/BrewForecast/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Self-hosted brewery inventory, demand forecasting and production scheduling with read-only Loyverse POS integration.

**Status:** development; live account validation and release readiness checks are required before production use.

## Operator workspace guide

The Dashboard is the default landing page. Use the grouped header to move between the following workspaces.

| Workspace | What to do |
| --- | --- |
| Dashboard | Review stock and demand priorities, upcoming production and POS synchronization status. |
| Beers & Inventory | Record physical counts, inspect stock pools, review inventory events and demand forecasts. |
| Production | Review equipment reservations, batch stages and planned dates; schedule batches and record actual packaged yield. |
| Analytics | Review historical sales, seasonality, comparable completed months, measured channel volumes, aggregate forecast accuracy and POS verification. |
| Settings | Open Settings home for beer configuration, POS product mappings, synchronization, historical import and operational logs. |

Use the Volumes selector to display liters, US beer barrels or standard sixtel equivalents. This is a browser display preference, not a change to stored quantities, configurable keg capacities or accounting. Color theme supports light, dark and system preferences. Dates and timestamps use the brewery's configured conventions; historical month boundaries use America/Costa_Rica.

### Daily operating sequence

1. Review the Dashboard and verify receipt freshness. If necessary, queue Sync Now and inspect the worker result.
2. Configure each beer's house-brewed or purchased supply type and enabled serving formats. Mark non-beer POS variants as excluded rather than mapping them to beer.
3. Record physical opening counts before relying on depletion projections. On-demand cans drawn from keg stock share the physical draft pool; separately packaged cans have their own pool. Do not count shared stock twice. Purchased products do not require a brewing event.
4. Inspect forecast warnings, demand channels, brew/order deadlines and conditional scheduled arrivals. Exclude external keg distribution from projected demand if the brewery does not distribute kegs; historical deductions remain unchanged.
5. Use the production calendar and batch cards to review planned vessel reservations. A reported stage is not proof of actual occupancy. Advance stages as work occurs and enter actual draft and can yield only when packaging completes.
6. Review recent inventory events and correct errors with the audit-preserving edit, delete or restore actions. Expand detailed stock balances, batch schedules and equipment reservations when precise records are needed.

### Historical analytics and verification

Use the Analytics workspace tabs to inspect complete-month comparisons, seasonal patterns, channel sales and historical forecast accuracy. Chart points support keyboard and pointer inspection. Missing or incomplete measurements are not zero; aggregate historical backtests are not per-beer daily accuracy measurements. Refunds can create signed negative channel contributions.

Import completed monthly historical records using the historical import preview in Settings. Eligible completed months can be reconciled automatically against observed POS data; automatic reconciliation is distinct from independent manual verification. Use POS Verification to review the month, resolve unmapped products, compare an independent Back Office report and approve only when evidence supports it. A subsequent change to source receipts or mappings can invalidate verification.

### Automated acceptance and limitations

CI exercises six primary workspaces at 320, 390, 768, 1024 and 1440 pixel widths in light and dark mode (60 combinations), keyboard navigation, chart interactions, production reservations, and the isolated API/database workflow from opening stock through POS sales and idempotent packaging. Document-level overflow is checked; detailed tables retain local scrolling. These Chromium checks do not establish full WCAG conformance or compatibility with every browser/device.

The web and offline editions both build in CI. Live operational functions require the server; the offline edition is not an offline inventory ledger. Live Loyverse and SMTP acceptance, NAS storage permissions, backup/restore drills and actual physical stock reconciliation still require the operator checks below.

## Development

```bash
npm ci
npm run build:web
python -m pip install -r requirements-dev.txt
python -m uvicorn brewforecast.api:app --port 8080
```

Run the inherited checks with `python -m pip install -r requirements-dev.txt`, `python -m pytest -q`, and `npm run test:smoke` (install Chromium with `npx playwright install chromium` first).

## Container development

```bash
cp .env.example .env
# Set BREWFORECAST_PASSWORD in .env before startup.
docker compose up -d --build
curl http://localhost:8080/health
```

QNAP deployments use compose.qnap.yaml and a persistent /data mount. See the deployment and recovery runbook below. The container requires HTTP Basic credentials at startup. Use HTTPS via a trusted reverse proxy; never expose Basic authentication over unencrypted public HTTP. Ensure the QNAP bind mount is writable by the configured numeric PUID/PGID (defaults 1000:1000 when unset).

## Implementation roadmap

1. FastAPI backend, SQLite migrations, health and authenticated application access.
2. Read-only Loyverse receipts/items synchronization with pagination, retries and idempotent updates.
3. Beer configuration, serving-volume mappings and opening stock as of a defined timestamp.
4. Auditable stock ledger, reconciliation, refunds, waste, distribution and batch receipts.
5. Demand forecasting, stockout-aware historical data, safety stock and brew deadlines.
6. Dashboard, production pipeline, tank scheduling and email alerts.
7. Deployment documentation and manual semantic-versioned release.

Use integer milliliters as the inventory unit, configurable keg capacity (default US sixtel approximately 19,558 mL), and configurable draft loss (initial default 4%). Never double-count measured waste and estimated losses. Separate cans and draft stock. Historical sales before an opening balance inform demand but do not reduce that balance. Missing mappings and stale syncs must be visible. Forecasts must distinguish actual stock from scheduled production and insufficient historical data.

## Security and release

Never commit POS credentials or real receipt data. The application will perform read-only requests to Loyverse. Preserve the template's pinned actions, container scan, build metadata and release workflow. Require green CI before squash-merging PRs and enforce at least 100% line coverage and 100% branch coverage independently across production backend code.

The template defaults to GHCR; configure Docker Hub variables and credentials separately before a Docker Hub release. No release has been published yet.

See [SECURITY.md](SECURITY.md) for vulnerability reporting.

## QNAP deployment and recovery

1. Create a persistent data directory writable by the configured non-root PUID/PGID. Restrict permissions and keep it on local storage (not a remote SQLite network filesystem).
2. Copy compose.qnap.yaml and .env.example to the deployment directory; rename the latter to .env and restrict it to owner read/write. Set IMAGE to a published, verified version, QNAP_DATA_DIR, HOST_PORT and a unique BREWFORECAST_PASSWORD. The image must actually exist before deployment.
3. Set a read-only Loyverse token in LOYVERSE_API_TOKEN. Leave it blank until ready to import. Set optional SMTP variables and enable BREWFORECAST_EMAIL_ENABLED only when recipients and TLS settings are verified.
4. Run docker compose -f compose.qnap.yaml up -d. Check app health and worker logs. Use a trusted HTTPS reverse proxy; do not expose Basic authentication over public HTTP.
5. Map imported products and establish a dated physical opening count for each beer/stock type. Confirm draft and can totals against actual stock before relying on projections.

### Online backup

Use SQLite's backup API, not a plain copy of a running WAL database. Example (from the Compose directory):

```sh
docker compose -f compose.qnap.yaml exec -T app /opt/venv/bin/python -m brewforecast.backup backup /backups/brewforecast-2026-12-03.db
docker compose -f compose.qnap.yaml exec -T app /opt/venv/bin/python -m brewforecast.backup verify /backups/brewforecast-2026-12-03.db
```

Use unique dated filenames, copy verified snapshots to another storage device, and apply a retention policy. The command does not overwrite backups. Protect backups as confidential brewery data.

### Offline restore

Stop **both** app and worker and confirm no other process has the database open. Keep a copy of the current database, WAL and SHM files together outside the active path. Move these files aside only after shutdown; never delete the only copy. Restore into an absent database filename using a one-off container:

```sh
docker compose -f compose.qnap.yaml stop worker app
# Move existing brewforecast.sqlite3 and any -wal/-shm sidecars to a safe archive first.
docker compose -f compose.qnap.yaml run --rm --no-deps app /opt/venv/bin/python -m brewforecast.backup restore /backups/brewforecast-2026-12-03.db --offline-confirmed
docker compose -f compose.qnap.yaml up -d
```

Verify application health, stock counts, mappings and batch records. An older backup may require schema migration at startup. A backup from a newer schema is rejected. Test recovery in a disposable deployment before relying on it.

### External integration acceptance checks

Use a private deployment with test/authorized data; never paste credentials into issue reports or commit them. Confirm successful POS receipt and item import, compare totals against Back Office, verify cancellation/refund behavior, and check that a second sync does not duplicate records. Verify worker logs and receipt watermark progression over multiple cycles. For SMTP, configure an authorized test recipient and observe a genuine alert plus deduplication; disable email again if not ready. These live checks are operator acceptance requirements, not claimed by mocked CI.

## Operational logging

Set BREWFORECAST_LOG_LEVEL to DEBUG, INFO (default), WARNING, ERROR or CRITICAL. LOG_LEVEL remains a fallback. The app and worker emit one JSON object per line to stdout with UTC timestamp, severity and stable event name. HTTP logs use route templates, status and elapsed milliseconds; successful health/static requests are DEBUG to avoid routine noise. Inventory and production logs record committed changes using internal numeric identifiers and volume, not operator notes or names. Sync logs report resource, count, outcome and duration; SMTP logs report delivery/suppression/failure without addresses or message contents. Exception types are logged instead of exception messages and tracebacks. Raw Uvicorn access logs and verbose HTTP client logs are disabled to prevent URL/query or secret leakage. Docker Compose already rotates logs at 10 MB with three files per service. Inspect using docker compose -f compose.qnap.yaml logs --tail=100 app worker. App and worker also persist separate allowlisted JSON lines in logs/ beside the database (normally /data/logs). Each service defaults to 5 MiB per file and three rotated backups; configure BREWFORECAST_LOG_MAX_BYTES (1024–20971520) and BREWFORECAST_LOG_BACKUPS (1–10). Files are mode 0600 in a mode 0700 directory; retain a single writer per service. If persistent storage is unavailable, stdout remains available and a sanitized warning is emitted. Logs are operational diagnostics, not a substitute for the persistent inventory ledger and mapping audit.

## Backend coverage gate

Run the full suite and measure both lines and branches:

```sh
python -m pytest -q --cov=brewforecast --cov-branch --cov-report=term-missing --cov-report=json:coverage.json --cov-fail-under=100
python scripts/check_coverage.py coverage.json
```

CI independently requires at least 100% line coverage and 100% branch coverage; a high line score cannot compensate for inadequate branch coverage. The JSON report is retained as a CI artifact. Frontend coverage is a separate measurement and is not represented by these backend numbers.

### Automatic backups

The worker checks for a verified daily UTC snapshot on startup and every 86400 seconds by default. Configure BREWFORECAST_BACKUP_ENABLED, BREWFORECAST_BACKUP_SECONDS, BREWFORECAST_BACKUP_RETENTION_DAYS and optional BREWFORECAST_BACKUP_DIR. Retention is applied only after today's snapshot verifies, only to auto-brewforecast-YYYY-MM-DD.db regular files, and never to manual snapshots. A corrupt same-day snapshot is reported as a failure and must be moved aside by the operator before retry. Local snapshots do not replace off-device backups; copy them to independent protected storage. A shorter interval can retry failures sooner without creating multiple snapshots per UTC day.

### Annual seasonal demand

An optional data-driven calendar-month model competes against rolling averages and weekday patterns on the same held-out observations. It requires two distinct completed year-months with at least 20 eligible days for every month of the year. Only completed historical months contribute; the current partial month and future data never enter historical predictions. The model uses the two most recent sufficiently observed years per month and is selected only on lower backtest MAE. History is capped at three years; if history is insufficient, the existing models remain available. Seasonality is based on actual recorded beer sales, not assumed tourist multipliers. Historical availability and receipt completeness remain important limitations. Seasonal stock projections follow calendar months; the combined annual and weekday model is described below.

### Frontend coverage

Chromium exercises operational workflows and records executed JavaScript source ranges. CI requires at least 91% non-whitespace executed-source character coverage for each shipped browser JavaScript module; missing modules count as zero and source mismatches fail. This metric is not equivalent to instrumented JavaScript line or branch coverage. CI logs and the retained `frontend-coverage/uncovered-source.txt` artifact list uncovered fragments with one-based line and UTF-16 column locations (exclusive end column). Backend line and branch coverage are independently enforced at 100%. Run `npm run build:web`, `npm run test:smoke` against a running development container, and `node scripts/check_frontend_coverage.mjs` to reproduce the report.

### Historical sales diagnostics

GET /api/pos/history (authenticated) and the forecast response expose aggregate receipt counts, observed date bounds, receipt-free gaps of at least seven complete calendar days, trailing receipt-free days, and watermark freshness. Dates use the brewery's Costa Rica timezone by default. Completeness remains explicitly unverified: gaps may be real closures, and a successful API import cannot independently prove that historical POS records are complete. Compare against Loyverse Back Office reports before trusting long-range forecasts. No customer identities or raw receipts are returned.

### Combined annual and weekday demand

A seventh candidate (`annual_weekday`) learns an 84-cell calendar-month and weekday profile. It requires two qualifying completed year-months for each month, with at least 20 eligible dates and two observations of every weekday in each year-month. Years receive equal weight. It competes on the same held-out MAE as simpler candidates, which win ties. Calendar-day depletion and reorder quantities follow the selected profile, including month transitions and conditional scheduled arrivals. This model needs substantial reliable historical sales; the application does not infer tourist multipliers or assume historical completeness.

### Historical monthly sales API

Schema 8 stores brewery-wide monthly sales independently from POS and stock events. GET /api/history/monthly returns ordered records with calculated physical volumes. POST /api/history/monthly/import accepts `{\"rows\":[{\"month\":\"2025-01-01\",\"taproom_pints\":100,\"distribution_kegs\":2,\"distribution_cans\":24,\"pint_ml\":473,\"keg_ml\":19558,\"can_ml\":473}]}` (synthetic example). Use authentication and the X-BrewForecast-Request: 1 header for writes. Choose volumes applicable to each month; do not assume modern packaging sizes for older records. Quantities and serving volumes are integers. Only completed months are accepted. Identical reimports are idempotent; any conflicting existing month aborts the complete import. Financial figures are not stored by this API. Monthly history can inform seasonal demand forecasts and rolling backtests, but never alters physical inventory.

### Historical hybrid forecasting

The historical_hybrid candidate combines normalized brewery-wide taproom seasonality (shrunk halfway toward neutral) with beer-specific recent POS weekday rates, shrunk toward the recent mean. It uses complete historical years as normalization anchors, eligible completed months from incomplete years with at least three observations, and prior eligible POS observations at each validation cutoff. Incomplete years are scaled against matching anchor months rather than treated as full years. At least 28 prior eligible days and three observations per weekday are required. It competes against existing models on identical held-out days and loses ties. It is currently restricted to draft-only demand; distribution and packaged sales are not assigned unrelated aggregate factors. Monthly imports never generate POS receipts or inventory movements. Backtested performance remains conditional on the completeness of source history.


### Deployment acceptance checklist

Run from the QNAP Compose project directory after the app has initialized its database. Use a verified image version or digest rather than a floating latest tag for a controlled rollout.

```sh
docker compose -f compose.qnap.yaml ps
docker compose -f compose.qnap.yaml exec -T app /opt/venv/bin/python -m brewforecast.preflight
docker compose -f compose.qnap.yaml exec -T app /opt/venv/bin/python -m brewforecast.preflight --network
docker compose -f compose.qnap.yaml exec -T worker /opt/venv/bin/python -m brewforecast.worker_health
docker compose -f compose.qnap.yaml logs --tail=100 app worker
```

The preflight probes configured external connections only when requested; it does not import sales or deliver email. A disabled or not_checked probe is not a successful integration test. Do not publish configuration dumps, tokens or raw receipts. The worker health check verifies worker activity rather than merely process existence.

Before using brew recommendations for actual production, record evidence for each acceptance criterion:

| Criterion | Required evidence |
| --- | --- |
| Release identity | Verified image digest, application version and passing CI for the exact release commit |
| Storage | Persistent writable local data directory; successful backup and disposable offline restore |
| Authentication | Unauthenticated application and data requests rejected; health endpoint exposes no private records; HTTPS terminates at trusted proxy |
| POS synchronization | Completed historical import; receipt totals reconciled to Back Office for representative months, including cancellations and refunds |
| Mapping | All relevant beer variants mapped to actual serving volume and stock type; non-beer products explicitly ignored |
| Historical data | Preview and import completed months; check physical volumes before and after the August 2026 can-size transition; repeat import is unchanged |
| Inventory | Dated opening counts independently checked against physical draft and packaged stock; historical sales do not deduct again |
| Forecasting | Inspect low-data and stale-data warnings, per-channel estimates, monthly backtest MAE/WAPE/bias and brew-by dates; reconcile sample calculations |
| Production | Schedule a test batch in a disposable database, verify equipment reservations and confirm actual packaging changes stock exactly once |
| Worker | Observe multiple synchronization cycles and a verified backup; verify heartbeat and failure status |
| Notifications | If enabled, confirm an actual authorized test alert, TLS and duplicate suppression |
| Recovery | Record rollback image digest and verified backup; rehearse restore separately before upgrading production |

Never run synthetic inventory or production transactions against the live brewery database. Live acceptance is an operator sign-off, not a result inferred from mocked automated tests. Packaged-can POS demand currently combines retail and wholesale cans unless separately modeled; channel-level draft forecasts are informational alongside the shared-stock projection. Historical monthly backtests evaluate aggregate data rather than beer-level daily forecast accuracy.

### Historical accuracy and channel demand

The Historical sales view displays physical monthly volumes, matched-month year-over-year changes, normalized seasonal factors and rolling one-month-ahead model comparisons. MAE is absolute error in volume, RMSE emphasizes large misses, WAPE is absolute error relative to total actual volume (unavailable for zero total), and positive bias indicates overprediction. The monthly backtest API also reports MASE: the mean absolute error normalized at each origin by the mean absolute difference between consecutive training-month volumes. A score below one indicates smaller errors than that historical naive scale; it is unavailable if any origin has a zero scale. Months missing from history are not bridged when calculating this scale. These additional metrics are diagnostic; the existing lowest-MAE model selection is unchanged. Missing months are not treated as zero. Taproom and distribution keg estimates use independent observed histories; only taproom draft receives the draft-loss adjustment. Both use one shared physical draft inventory.


### Independent monthly POS report reconciliation

In Historical sales, select a completed month under Verify historical POS coverage. Obtain an independent Loyverse Back Office report covering the same calendar month in America/Costa_Rica, all stores represented by the receipt import, and all mapped beer channels. Exclude cancelled receipts and subtract refunds. Separate taproom draft pint units, distribution keg units, and can units; normalize report units consistently with the mapped POS variants. Enter all three net totals explicitly, including zero where independently confirmed, and a non-sensitive report reference of at least ten characters.

Select Compare external report to see imported net units, independently reported net units, and signed differences (imported minus external). Investigate missing receipts, inconsistent date boundaries, incomplete store selection, channel classification, refunds and unmapped/invalid lines before approval. Do not approve a discrepancy or substitute the imported totals for independent evidence. A successful sync watermark and matching aggregate totals are not proof of individual receipt completeness; offsetting discrepancies may exist. Manually confirm the scope and approve only after reviewing the original report.

The authenticated POST /api/history/monthly/verification/{month}/compare endpoint accepts the external report and performs a read-only comparison. The verification PUT endpoint rechecks the supplied report and observation fingerprint in a write transaction, storing evidence alongside the approval. Existing legacy attestations remain supported for compatibility; they are not evidence of a structured aggregate comparison. Revoke an approval if its external evidence proves unreliable. Later receipt or mapping changes invalidate the observation fingerprint.

Operator acceptance: in a disposable deployment, compare a known matching month and a deliberately mismatched synthetic report; verify that mismatches cannot be approved, that a zero-sales month requires explicit independent zeros, and that approval/revocation leave POS receipts and physical inventory unchanged. Before relying on real historical data, repeat the matching comparison against an authorized independent Back Office export. Never put real report contents, customer details, credentials or production data into tests or GitHub issues.


### Manual POS synchronization

On Brewery overview, use Sync Now to queue a read-only Loyverse synchronization through the existing worker. Authentication must be configured, and the worker must report POS synchronization enabled and running. The request does not execute in the web process. Use Refresh sync status to inspect queued, running, succeeded, failed or interrupted states. A duplicate request is coalesced while queued or running; after completion or interruption a five-minute cooldown applies. The worker checks for requests approximately every five seconds while idle, but existing jobs finish first. A queued manual request substitutes for a due periodic POS sync, resetting its normal interval after completion.

The singleton request survives app and worker restarts in schema v16. After taking the exclusive worker lock, a restarting worker marks an abandoned running request interrupted; it does not claim that the import succeeded. Retry after cooldown and inspect worker logs and receipt watermark. Scheduled synchronization continues independently. The manual request uses the same read-only Loyverse import path and existing resource locking. No POS writes are performed.

The authenticated GET and CSRF-protected POST /api/pos/manual-sync endpoints expose request status and enqueue respectively. POST returns 202 for accepted or coalesced requests, 429 during cooldown, and 503 when the POS worker is unavailable. Test with synthetic data before live operator acceptance; never expose credentials or raw receipts in logs or issue reports.


### QNAP runtime UID/GID

Both QNAP services use Docker's native numeric user mapping from PUID and PGID. Set these to the dedicated NAS account and group that own or have appropriate access to the persistent data directory. For example, PUID=1000 and PGID=100 are valid; deployments without these variables retain 1000:1000. The example environment already specifies PGID=100, so verify the existing ownership before adopting it. Local named-volume Compose deployments retain the image's default node identity.

For an existing deployment, record current numeric ownership and permissions, take and verify a backup, stop app and worker, and have the NAS administrator adjust only the dedicated data directory and its contents as needed, including SQLite sidecars, lock files, logs and backups. Preserve restrictive permissions and NAS ACLs. Do not recursively change ownership of a shared parent directory or use chmod 777. Start both services and run preflight as documented above. Check the runtime_identity, database and database_directory probes. Docker passes the same configured numeric identity to both services; startup rejects invalid, root or mismatched identities and a non-writable data mount. The container never changes host ownership or starts a privileged initialization process.

CI checks an arbitrary non-root numeric identity with no matching image account, successful database creation, rejection of root and rejection of an unwritable mount. Actual QNAP ACL and ownership acceptance remains an operator check.


### Isolated QNAP backup storage

Set QNAP_BACKUP_DIR to an existing dedicated host directory outside QNAP_DATA_DIR, preferably on independent storage. The default is /share/Data/backups/brewforecast. Both services mount it at /backups and require isolated storage for automatic snapshots. Prepare the directory with restrictive permissions and appropriate access for the configured PUID/PGID. The preflight backup_isolation probe rejects missing, overlapping, aliased or unwritable mounts. Automatic backup validates storage before writing or applying retention; a failed probe does not prune existing snapshots.

Migration: stop the worker and app, prepare the new directory, copy existing verified snapshots from the old data-directory backups subdirectory to the new host directory without overwriting files, and verify the copies. Keep the original snapshots until recovery has been tested. Start the services and run preflight. The documented QNAP CLI examples now use /backups. Local named-volume deployments retain their previous default backup directory.

Restore drill: use a disposable data mount and a verified snapshot, with all services stopped in that disposable deployment. Restore into an empty database path using --offline-confirmed, verify the restored database, compare representative stock counts, beers and mappings, and confirm that the source database is unchanged. Never rehearse a restore against the live production database. CI uses synthetic data only.

Separate mount paths are not proof of separate physical disks or fault domains. Host bind-mount ancestry cannot be fully established from inside a container. Verify on the NAS that the backup directory is not nested under the live data directory, and maintain independent off-NAS copies for device failure or accidental deletion.

### Use mounted credentials instead of plaintext environment variables

Pass an absolute container path through the corresponding `_FILE` setting.
Mount each file read-only onto the service that needs it.

| Service | Credential file settings |
| --- | --- |
| App | `BREWFORECAST_PASSWORD_FILE` (required unless set directly), optional `BREWFORECAST_USERNAME_FILE`, optional `BREWFORECAST_WHOLESALE_TOKEN_FILE` |
| Worker | Optional `LOYVERSE_API_TOKEN_FILE` (read-only POS sync), optional `SMTP_USERNAME_FILE` and `SMTP_PASSWORD_FILE` (use together when SMTP authentication is needed) |

For example, mount a password file at `/run/secrets/brewforecast_password` on
the app only, then set `BREWFORECAST_PASSWORD_FILE=/run/secrets/brewforecast_password`.
Create each host file with restrictive permissions such as `0400`, owned
by the effective container UID, or `0440` with a deliberately assigned service
group. On QNAP, set ownership/ACLs on the underlying file rather than relying
on Compose to remap UID or GID for a bind mount. These settings accept Compose
secrets or equivalent read-only file bind mounts. Use a regular UTF-8
file up to 4 KiB with a single nonblank value and optional final LF or CRLF.
Never store actual credentials in the deployment configuration or repository.

Omit unused `_FILE` settings. A nonempty direct value plus the corresponding
`_FILE` is an error; existing direct configuration is still supported. When
separating app and worker credentials, list each service's variables explicitly
or use separate service environment files. Do not attach the stock shared
`.env` service file to both services in an isolated stack. App authentication
and the optional wholesale bearer are read at startup; recreate the app to
apply a changed file. Recreate the worker during credential rotation too so
any changes in enabled credentials take effect.

For file-backed, service-specific configuration, run
`python -m brewforecast.preflight --role app` or
`python -m brewforecast.preflight --role worker` inside the relevant
container (use `/opt/venv/bin/python` in the supplied image).
The default `--role all` supports legacy combined configuration.
The optional `--network` switch probes only worker integrations when enabled.

### Optional BrewCRM wholesale contract v1

Set BREWFORECAST_WHOLESALE_TOKEN to a unique high-entropy secret of at least
32 characters on both services. An empty or short token disables access.
Use HTTPS on a private network. POST /api/v1/wholesale/projection requires
Authorization Bearer credentials and X-BrewForecast-Request set to 1.
This service credential cannot substitute for operator credentials elsewhere.

Send a complete events array (up to 1000) with event_id, variant_id,
package (can, draft or sixtel), integer quantity, state and optional receipt
number. Each variant must map to the correct package volume in BrewForecast.
Identical retries are idempotent. Conflicting entries return 409. A matching
noncancelled sale supersedes a commitment. Potential, fulfilled and cancelled
events add zero committed_ml. Only include a receipt when it fully settles
the event. Split partial orders into distinct event IDs before reconciliation.

The response contains current inventory in ml, POS watermark, active equipment
capacity, scheduled batches and a separate demand projection. No CRM identity
or contact data is accepted. The projection never writes inventory, receipts
or the training history. Existing forecasts remain independent.

### Effective-dated POS serving volume changes

Schema 17 adds an explicit per-variant serving history without changing existing
mappings or receipt records. The operator-authenticated GET and POST
`/api/pos/mappings/{variant_id}/serving-history` endpoints list and append
changes. POST requires `effective_date` (a Costa Rica calendar date),
integer `serving_ml`, a reason of at least ten characters, and
`confirm_historical_recalculation: true`, plus the normal write protection
header. A change takes effect at local midnight, including for historical
receipts; the most recent applicable change wins. Dates before the first
change retain the existing mapping volume. A future change does not affect
current stock or wholesale projections. Repeating an identical entry is
idempotent; a conflicting entry at the same date is rejected. Existing
historical remapping is blocked once a variant has dated serving history,
to prevent inadvertently changing its baseline.

For example, configure a 473 ml baseline and an explicit 355 ml change
only after independently confirming the actual transition date. Existing
monthly packaging defaults use August 1, 2026; they do not prove when a
particular POS variant changed. Do not infer a transition from a current
serving size. Variants that were replaced rather than reused may not need
dated changes. This API recalculates historical receipt-based physical
depletion, daily demand and current wholesale quantities; the aggregate
monthly report and packaging-setting workflow remain distinct. Verify a
disposable copy and physical counts before applying changes to live data.
Schema 18 adds audited correction and reversal. POST
`/api/pos/mappings/{variant_id}/serving-history/{effective_date}/correct`
requires the selected entry's exact `expected_recorded_at`, a reason,
historical recalculation confirmation, and either a replacement object
with effective_date and serving_ml or null to remove that override.
The replacement date cannot collide with another recorded change.
The operation is transactional; stale entries are rejected. GET
`/api/pos/mappings/{variant_id}/serving-audit` returns previous and
replacement records, reason and timestamp. Removing an override returns
volume selection to the next applicable earlier entry or baseline. An
operator-facing browser editor remains to be implemented.


### Calendar-horizon backtest diagnostics

The authenticated GET /api/forecast/backtests endpoint returns per-physical-pool
rolling-origin diagnostics for 7, 14, 30, 60, 90 and 180 calendar-day demand.
It is separate from the normal dashboard forecast request. The evaluation
uses up to three years of available receipt history and skips any target
window containing a missing or known stockout-censored day. Receipt-free gaps of at least seven days (including a trailing gap) are treated as unknown, not zero demand; shorter gaps and incomplete imports remain a limitation. Each origin
uses at least 14 eligible observations in the preceding 90 calendar days.
Non-overlapping targets allow more interpretable sample counts. Recent daily
rate, weighted moving averages and exponential smoothing compete on the same
targets; the baseline wins ties. MAE, RMSE, WAPE and bias describe cumulative
volume errors (WAPE is null for zero observed volume). Results with fewer
than three windows are explicitly insufficient history. The lowest error
on these samples is a diagnostic, not an independently confirmed superior
model or automatic replacement for the operational forecast. Historical POS
completeness is still unverified; no calibrated intervals are implied.

### Advisory safety stock policy preview

Authenticated POST /api/forecast/safety-stock/preview evaluates a chosen
beer and physical stock pool without changing settings or inventory. Choose
fixed minimum ml, additional calendar days of predicted coverage, or the
variability approximation. Lead demand follows the selected calendar model
and the beer's configured brewing/purchase lead days. Variability requires
at least 28 eligible daily observations; its normal approximation assumes
independent daily demand and lead-time uncertainty and is not a calibrated
stockout probability. The caller may supply a target service level,
lead-time standard deviation and explicit seasonal multiplier. The response
separates expected lead demand, safety buffer, trigger and physical count.
A purchased beer reports order rather than brew. Unknown stock or history
is clearly indicated. This increment previews policies only: it does not
persist them, reserve stock, account for scheduled receipts in the trigger,
or alter the existing operational brewing deadline.

Persist a beer's physical-pool advisory policy using authenticated
`PUT /api/forecast/safety-stock/policies` with the same validated policy
payload as preview. GET lists saved policies; DELETE
`/api/forecast/safety-stock/policies/{beer_id}/{stock_type}` clears one policy.
Configured policies appear as `configured_safety_stock` in forecast rows.
A shared keg pool has one draft policy, not separate can stock. This migration
does not modify existing counts or automatically replace the operational
brewing deadline; scheduled supply and reservation-aware triggers remain
separate work.

### Read-only production slot preview

Authenticated POST /api/production/slot-preview (normal write-protection header)
accepts beer_id, earliest_brew_date, latest_ready_date, fermentation_days,
conditioning_days, draft_ml and can_ml. It searches up to 365 calendar days,
with explicitly supplied stage durations, for the earliest feasible
non-overlapping slot. It selects active vessels that can hold the proposed
total packaged yield, preferring the smallest available capacity and then
stable equipment ID. The response either contains the proposed vessel IDs
and dates or an infeasibility reason. Purchased beer and invalid stock
formats are rejected. It never creates a batch or changes inventory.
Operators may use the resulting proposal with a unique batch_key in the
existing batch creation endpoint, which independently rechecks constraints.
This is an insertion preview, not a global demand optimizer; it does not
model cleaning buffers, maintenance dates, locked schedules or actual tank
occupancy beyond currently recorded active reservations.

The opt-in calendar-horizon backtests also return `uncertainty`: qualified
P10/P50/P90 empirical demand scenarios using the fixed recent-rate baseline
and residuals from at least ten complete, non-overlapping historical windows.
The observed interval coverage uses only prior residuals at each evaluation
origin. With few validation windows, coverage remains very uncertain; missing
history yields null scenarios. Stock pressure is the fraction of empirical
demand samples reaching known opening stock (zero-demand samples excluded).
It assumes no incoming production, is not a calibrated stockout probability,
and must not be interpreted as an operational forecast or a brewing trigger.

To manage effective-dated receipt volumes, open Settings → POS mappings, expand
a mapped beer variant, then expand **Dated serving history** and load its records.
Enter the confirmed local effective date, volume in mL and reason, and acknowledge
historical recalculation. Corrections can move an effective date or change the
volume; reversals remove an incorrect dated override while retaining its audit
record. Refresh after a concurrent edit. The base mapping applies before the
first override. Verify the actual effective date from brewery records and
reconcile physical stock after changing historical volumes.
