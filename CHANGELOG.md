# Changelog

## 1.0.0 - 2026-12-29

- Initial public release of **Workshop Coffee for Home Assistant** (`workshop_coffee`).
- Async Smartrr customer portal API client (`https://api.smartrr.com/customer`) with two auth modes:
  - Shopify storefront session Cookie (auto-renews 10-day Smartrr HMAC signatures),
  - Direct portal signature / `view-source:` HTML snippet (with native Home Assistant Reauth flow).
- Pure-Python RFC 5545 RRule + `skips[]` projection engine with UK working-day dispatch, Royal Mail 48h estimated arrival, and espresso (7d) / filter (5d) degas-window tracking.
- 12 sensors, 4 binary sensors, live calendar entity (`calendar.workshop_coffee_schedule`), 5 action buttons, and 9 domain services.
- Interactive custom Lovelace card (`workshop-coffee-card`) auto-registered with SHA256 cache-busting and a visual editor.
- Self-hosted Streamable HTTP companion MCP server (`workshop-coffee-mcp`) published to GHCR with `confirm=False` dry-run guards on every write tool.
