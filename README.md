# BrewForecast

[![CI](https://github.com/dwightmulcahy/BrewForecast/actions/workflows/ci.yml/badge.svg)](https://github.com/dwightmulcahy/BrewForecast/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Self-hosted brewery inventory, demand forecasting and production scheduling with read-only Loyverse POS integration.

**Status:** development; live account validation and release readiness checks are required before production use.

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

QNAP deployments use compose.qnap.yaml and a persistent /data mount. See the deployment and recovery runbook below. The container requires HTTP Basic credentials at startup. Use HTTPS via a trusted reverse proxy; never expose Basic authentication over unencrypted public HTTP. Ensure the QNAP bind mount is writable by UID/GID 1000 (container node user).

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

Never commit POS credentials or real receipt data. The application will perform read-only requests to Loyverse. Preserve the template's pinned actions, container scan, build metadata and release workflow. Require green CI before squash-merging PRs and enforce at least 91% line coverage and 91% branch coverage independently across production backend code.

The template defaults to GHCR; configure Docker Hub variables and credentials separately before a Docker Hub release. No release has been published yet.

See [SECURITY.md](SECURITY.md) for vulnerability reporting.

## QNAP deployment and recovery

1. Create a persistent data directory writable by container UID/GID 1000. Restrict permissions and keep it on local storage (not a remote SQLite network filesystem).
2. Copy compose.qnap.yaml and .env.example to the deployment directory; rename the latter to .env and restrict it to owner read/write. Set IMAGE to a published, verified version, QNAP_DATA_DIR, HOST_PORT and a unique BREWFORECAST_PASSWORD. The image must actually exist before deployment.
3. Set a read-only Loyverse token in LOYVERSE_API_TOKEN. Leave it blank until ready to import. Set optional SMTP variables and enable BREWFORECAST_EMAIL_ENABLED only when recipients and TLS settings are verified.
4. Run docker compose -f compose.qnap.yaml up -d. Check app health and worker logs. Use a trusted HTTPS reverse proxy; do not expose Basic authentication over public HTTP.
5. Map imported products and establish a dated physical opening count for each beer/stock type. Confirm draft and can totals against actual stock before relying on projections.

### Online backup

Use SQLite's backup API, not a plain copy of a running WAL database. Example (from the Compose directory):

```sh
docker compose -f compose.qnap.yaml exec -T app /opt/venv/bin/python -m brewforecast.backup backup /data/backups/brewforecast-2026-12-03.db
docker compose -f compose.qnap.yaml exec -T app /opt/venv/bin/python -m brewforecast.backup verify /data/backups/brewforecast-2026-12-03.db
```

Use unique dated filenames, copy verified snapshots to another storage device, and apply a retention policy. The command does not overwrite backups. Protect backups as confidential brewery data.

### Offline restore

Stop **both** app and worker and confirm no other process has the database open. Keep a copy of the current database, WAL and SHM files together outside the active path. Move these files aside only after shutdown; never delete the only copy. Restore into an absent database filename using a one-off container:

```sh
docker compose -f compose.qnap.yaml stop worker app
# Move existing brewforecast.sqlite3 and any -wal/-shm sidecars to a safe archive first.
docker compose -f compose.qnap.yaml run --rm --no-deps app /opt/venv/bin/python -m brewforecast.backup restore /data/backups/brewforecast-2026-12-03.db --offline-confirmed
docker compose -f compose.qnap.yaml up -d
```

Verify application health, stock counts, mappings and batch records. An older backup may require schema migration at startup. A backup from a newer schema is rejected. Test recovery in a disposable deployment before relying on it.

### External integration acceptance checks

Use a private deployment with test/authorized data; never paste credentials into issue reports or commit them. Confirm successful POS receipt and item import, compare totals against Back Office, verify cancellation/refund behavior, and check that a second sync does not duplicate records. Verify worker logs and receipt watermark progression over multiple cycles. For SMTP, configure an authorized test recipient and observe a genuine alert plus deduplication; disable email again if not ready. These live checks are operator acceptance requirements, not claimed by mocked CI.

## Operational logging

Set BREWFORECAST_LOG_LEVEL to DEBUG, INFO (default), WARNING, ERROR or CRITICAL. LOG_LEVEL remains a fallback. The app and worker emit one JSON object per line to stdout with UTC timestamp, severity and stable event name. HTTP logs use route templates, status and elapsed milliseconds; successful health/static requests are DEBUG to avoid routine noise. Inventory and production logs record committed changes using internal numeric identifiers and volume, not operator notes or names. Sync logs report resource, count, outcome and duration; SMTP logs report delivery/suppression/failure without addresses or message contents. Exception types are logged instead of exception messages and tracebacks. Raw Uvicorn access logs and verbose HTTP client logs are disabled to prevent URL/query or secret leakage. Docker Compose already rotates logs at 10 MB with three files per service. Inspect using docker compose -f compose.qnap.yaml logs --tail=100 app worker. Logs are operational diagnostics, not a substitute for the persistent inventory ledger and mapping audit.

## Backend coverage gate

Run the full suite and measure both lines and branches:

```sh
python -m pytest -q --cov=brewforecast --cov-branch --cov-report=term-missing --cov-report=json:coverage.json --cov-fail-under=91
python scripts/check_coverage.py coverage.json
```

CI independently requires at least 91% line coverage and 91% branch coverage; a high line score cannot compensate for inadequate branch coverage. The JSON report is retained as a CI artifact. Frontend coverage is a separate measurement and is not represented by these backend numbers.

### Automatic backups

The worker checks for a verified daily UTC snapshot on startup and every 86400 seconds by default. Configure BREWFORECAST_BACKUP_ENABLED, BREWFORECAST_BACKUP_SECONDS, BREWFORECAST_BACKUP_RETENTION_DAYS and optional BREWFORECAST_BACKUP_DIR. Retention is applied only after today's snapshot verifies, only to auto-brewforecast-YYYY-MM-DD.db regular files, and never to manual snapshots. A corrupt same-day snapshot is reported as a failure and must be moved aside by the operator before retry. Local snapshots do not replace off-device backups; copy them to independent protected storage. A shorter interval can retry failures sooner without creating multiple snapshots per UTC day.

### Annual seasonal demand

An optional data-driven calendar-month model competes against rolling averages and weekday patterns on the same held-out observations. It requires two distinct completed year-months with at least 20 eligible days for every month of the year. Only completed historical months contribute; the current partial month and future data never enter historical predictions. The model uses the two most recent sufficiently observed years per month and is selected only on lower backtest MAE. History is capped at three years; if history is insufficient, the existing models remain available. Seasonality is based on actual recorded beer sales, not assumed tourist multipliers. Historical availability and receipt completeness remain important limitations. Seasonal stock projections follow calendar months, and do not yet combine weekday and annual effects.

### Frontend coverage

Chromium exercises operational workflows and records executed JavaScript source ranges. CI requires at least 91% non-whitespace executed-source character coverage for each shipped browser JavaScript module; missing modules count as zero and source mismatches fail. This metric is not equivalent to instrumented JavaScript line or branch coverage. The backend's separate line and branch thresholds remain unchanged. Run `npm run build:web`, `npm run test:smoke` against a running development container, and `node scripts/check_frontend_coverage.mjs` to reproduce the report.

### Historical sales diagnostics

GET /api/pos/history (authenticated) and the forecast response expose aggregate receipt counts, observed date bounds, receipt-free gaps of at least seven complete calendar days, trailing receipt-free days, and watermark freshness. Dates use the brewery's Costa Rica timezone by default. Completeness remains explicitly unverified: gaps may be real closures, and a successful API import cannot independently prove that historical POS records are complete. Compare against Loyverse Back Office reports before trusting long-range forecasts. No customer identities or raw receipts are returned.

### Combined annual and weekday demand

A seventh candidate (`annual_weekday`) learns an 84-cell calendar-month and weekday profile. It requires two qualifying completed year-months for each month, with at least 20 eligible dates and two observations of every weekday in each year-month. Years receive equal weight. It competes on the same held-out MAE as simpler candidates, which win ties. Calendar-day depletion and reorder quantities follow the selected profile, including month transitions and conditional scheduled arrivals. This model needs substantial reliable historical sales; the application does not infer tourist multipliers or assume historical completeness.

### Historical monthly sales API

Schema 8 stores brewery-wide monthly sales independently from POS and stock events. GET /api/history/monthly returns ordered records with calculated physical volumes. POST /api/history/monthly/import accepts `{\"rows\":[{\"month\":\"2025-01-01\",\"taproom_pints\":100,\"distribution_kegs\":2,\"distribution_cans\":24,\"pint_ml\":473,\"keg_ml\":19558,\"can_ml\":473}]}` (synthetic example). Use authentication and the X-BrewForecast-Request: 1 header for writes. Choose volumes applicable to each month; do not assume modern packaging sizes for older records. Quantities and serving volumes are integers. Only completed months are accepted. Identical reimports are idempotent; any conflicting existing month aborts the complete import. Financial figures are not stored by this API. Monthly history does not yet affect forecasts or inventory; CSV preview and seasonal modeling are separate follow-up work.

### Historical hybrid forecasting

The historical_hybrid candidate combines normalized brewery-wide taproom seasonality (shrunk halfway toward neutral) with beer-specific recent POS weekday rates, shrunk toward the recent mean. It uses only completed historical years and prior eligible POS observations at each validation cutoff. At least 28 prior eligible days and three observations per weekday are required. It competes against existing models on identical held-out days and loses ties. It is currently restricted to draft-only demand; distribution and packaged sales are not assigned unrelated aggregate factors. Monthly imports never generate POS receipts or inventory movements. Backtested performance remains conditional on the completeness of source history.
