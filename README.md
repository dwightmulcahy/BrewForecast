# BrewForecast

[![CI](https://github.com/dwightmulcahy/BrewForecast/actions/workflows/ci.yml/badge.svg)](https://github.com/dwightmulcahy/BrewForecast/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Self-hosted brewery inventory, demand forecasting and production scheduling with read-only Loyverse POS integration.

**Status:** initial scaffold; no live sales integration or inventory forecasting yet.

## Development

```bash
npm ci
npm run build:web
npm start
```

Run the inherited checks with `python -m pip install -r requirements-dev.txt`, `python -m pytest -q`, and `npm run test:smoke` (install Chromium with `npx playwright install chromium` first).

## Container development

```bash
cp .env.example .env
# Set BREWFORECAST_PASSWORD in .env before startup.
docker compose up -d --build
curl http://localhost:8080/health
```

QNAP deployments will use compose.qnap.yaml and a persistent /data mount. Do not use the scaffold for production inventory. The container requires HTTP Basic credentials at startup. Use HTTPS via a trusted reverse proxy; never expose Basic authentication over unencrypted public HTTP. Ensure the QNAP bind mount is writable by UID/GID 1000 (container node user).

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

Never commit POS credentials or real receipt data. The application will perform read-only requests to Loyverse. Preserve the template's pinned actions, container scan, build metadata and release workflow. Require green CI before squash-merging PRs and enforce at least 90% coverage for new backend application code once introduced.

The template defaults to GHCR; configure Docker Hub variables and credentials separately before a Docker Hub release. No release has been published yet.

See [SECURITY.md](SECURITY.md) for vulnerability reporting.
