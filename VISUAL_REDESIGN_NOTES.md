# Visual workspace redesign: unreleased notes

This document describes merged development work, not a published version or deployment.

- Default visual Dashboard with operational priorities and grouped navigation.
- Inventory cards, counted-stock prioritization, persistent display units, expandable numerical detail and accessible event controls.
- Production vessel cards, planned reservation timeline, stage-aware batch management and conditional incoming supply.
- Historical analytics workspace with completed-month comparisons, seasonal heatmaps, signed measured channels, aggregate forecast accuracy, interactive chart points and POS reconciliation/verification feedback.
- Settings landing page grouping existing configuration, import, synchronization and logging tools.
- Shared light/dark styling, responsive navigation and keyboard focus restoration.
- Automated acceptance: five viewport sizes in both themes across six workspaces, plus isolated physical inventory/POS consumption/production packaging reconciliation and idempotence.

## Upgrade and operator checks

Use a verified release image only when one is published. Back up and verify the existing database before upgrade, check runtime UID/GID and backup isolation, and validate live POS data against independent Back Office reports. Review historical serving sizes, shared keg/can pools, non-beer mappings, purchased beers and distribution demand settings. Never run synthetic acceptance transactions on the live database.

CI uses synthetic data and cannot certify the live Loyverse account, SMTP delivery, NAS permissions or physical inventory. No release tag or deployment is created by these notes. See [README](README.md) for the operator guide and deployment checklist.
