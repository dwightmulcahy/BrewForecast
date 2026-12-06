# Security Policy

## Supported versions

Only the latest published release receives security updates. Users should
upgrade to the newest semantic-versioned release before reporting a problem.

## Reporting a vulnerability

Use the repository's private vulnerability reporting form at
`https://github.com/dwightmulcahy/BrewForecast/security/advisories/new`. If private reporting
is unavailable, open an issue requesting a private contact channel without
including exploit details, credentials, tokens, private URLs, or screenshots.

Include the affected version, deployment architecture, impact, and minimal
reproduction steps. Do not test against systems or accounts you do not own or
have permission to assess.

Never commit credentials, access tokens, `.env` files, production data,
browser profiles, or diagnostic captures containing private information.


## Deployment security review

The repository uses HTTP Basic authentication for a single trusted operator, not multi-tenant authorization. Require TLS at the reverse proxy, restrict direct access to the application port, and apply authentication rate limits at the proxy. Keep .env readable only by the deployment administrator; Docker administrators can inspect container environment variables and are inside the trust boundary. Use a dedicated read-only POS credential, rotate it after suspected exposure, and never expose the Docker socket to the application.

The application requires a custom request header for mutations and rejects cross-site Fetch Metadata requests. Logs suppress arbitrary exception messages, use bounded reads from fixed sources, and exclude raw POS records. POS access is read-only with redirects disabled; a stable whole-run lock serializes worker and CLI imports, in addition to per-resource locking. Manual requests require a healthy worker heartbeat. The QNAP services run with explicit non-root numeric identities, read-only root filesystems, dropped capabilities and no-new-privileges. Dedicated data and backup bind directories must already exist; do not allow Compose to silently create them.

CI validates Python and browser behavior, independent coverage gates, Compose configuration, numeric container identities, and image vulnerabilities (fixable HIGH/CRITICAL). Python requirements are version ranges rather than a fully locked reproducible dependency graph; review resolved dependencies at release time and maintain a separate lockfile improvement if reproducible builds are required. CI scanning cannot guarantee absence of vulnerabilities.

Before production acceptance, verify TLS and proxy rate limits, host permissions and ACLs, mount separation and independent off-NAS backups, worker health and actual read-only POS authorization, and a disposable recovery drill. Synthetic CI checks are not evidence that the live NAS, reverse proxy, credentials or physical backup media were inspected. Do not restore against a running production database.
