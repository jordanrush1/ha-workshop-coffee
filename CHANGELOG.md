# Changelog

## 1.1.1 - 2026-12-30

### Fixed
- **Storefront product enrichment with session cookie:** Include the Shopify `Cookie` header when fetching `/pages/manage-subscriptions` to extract the public Storefront `accessToken`, preventing Cloudflare HTTP 403 rejections over HTTP/1.1. This enables real product titles (e.g. `Single Origin Espresso Subscription`), `productType`, bag thumbnails, and sibling variant swap options inside Home Assistant and the companion MCP server.
- **Improved debug logging:** Log non-2xx responses and missing Storefront access tokens in `async_ensure_storefront_token()`.

## 1.1.0 - 2026-12-30

### Fixed
- **Minor-unit pricing conversion:** Fixed Smartrr integer/string pence prices (e.g. `"2600"` → `£26.00`, `"3000"` → `£30.00`, `"89050"` → `£890.50`) across subscriptions, line items, and orders while preserving legacy decimal strings.
- **Order history parsing:** Added support for real Smartrr `/orders-history` keys (`shopifyOrderLabel`, `orderProcessedDate`, `orderCurrency`, `totalNet`, `items[]`) so order numbers (e.g. `#115104`), dates, totals, and degas/ready-to-brew calculations populate accurately.
- **Product title & roast type enrichment:** Added anonymous Shopify Storefront GraphQL enrichment (cached 6h) to resolve real product titles (e.g. `Single Origin Espresso Subscription`), `productType`, product images, retail price, and sibling variants for inline swaps.
- **Hidden selling plans filtered:** Automatically hides internal `{{H}}` selling plans and flags the subscription's matching cadence group (`subscription_plans`).

### Added
- **3 new sensors (15 total):** `loyalty_points` (with redeemable rewards & estimated credit), `lifetime_spend` (with order count, spend this year & average order value), and `days_until_delivery` (with days until billing & skipped count).
- **Richer entity attributes:** Subscriber savings, shipping method/price, coffee bag image URL, product link, and sibling variant options.
- **Upgraded Lovelace card (`v1.1.0`):** Coffee bag thumbnail, subscriber savings & loyalty credit badges, inline **Reschedule**, **Frequency**, and **Swap variant** panels, plus a configurable **Recent Orders** list.
- **Enhanced diagnostics redaction:** Redacts additional Smartrr customer/payment/address metadata fields (`inferredPhone`, `searchableTextParameters`, `maskedNumber`, `lastDigits`, `paymentMethodName`, `deliveryAddress`, `formatted`, coordinates).
- **Companion MCP server (`v1.1.0`):** Synced all live Smartrr parsing fixes, Storefront GraphQL enrichment, `workshop_coffee_loyalty` tool, and lifetime stats in `workshop_coffee_status`.

## 1.0.0 - 2026-12-29

- Initial public release of **Workshop Coffee for Home Assistant** (`workshop_coffee`).
- Async Smartrr customer portal API client (`https://api.smartrr.com/customer`) with two auth modes:
  - Shopify storefront session Cookie (auto-renews 10-day Smartrr HMAC signatures),
  - Direct portal signature / `view-source:` HTML snippet (with native Home Assistant Reauth flow).
- Pure-Python RFC 5545 RRule + `skips[]` projection engine with UK working-day dispatch, Royal Mail 48h estimated arrival, and espresso (7d) / filter (5d) degas-window tracking.
- 12 sensors, 4 binary sensors, live calendar entity (`calendar.workshop_coffee_schedule`), 5 action buttons, and 9 domain services.
- Interactive custom Lovelace card (`workshop-coffee-card`) auto-registered with SHA256 cache-busting and a visual editor.
- Self-hosted Streamable HTTP companion MCP server (`workshop-coffee-mcp`) published to GHCR with `confirm=False` dry-run guards on every write tool.
