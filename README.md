# Workshop Coffee for Home Assistant

[![Validate](https://github.com/jordanrush1/ha-workshop-coffee/actions/workflows/validate.yml/badge.svg)](https://github.com/jordanrush1/ha-workshop-coffee/actions/workflows/validate.yml)
[![Docker](https://github.com/jordanrush1/ha-workshop-coffee/actions/workflows/docker.yml/badge.svg)](https://github.com/jordanrush1/ha-workshop-coffee/actions/workflows/docker.yml)

Full-featured **Home Assistant custom integration (HACS / Marketplace)**, **interactive Lovelace card**, and **companion self-hosted MCP server** for [Workshop Coffee](https://workshopcoffee.com) subscriptions (powered by Smartrr).

> **Zero telemetry & privacy-first:** Outbound requests go only to Workshop Coffee's storefront portal (`workshopcoffee.com`) and Smartrr's customer portal API (`api.smartrr.com/customer`). Diagnostics automatically redact all cookies, signatures, customer IDs, emails, and addresses.

---

## Features

### Home Assistant Integration (`workshop_coffee`)
- **Two authentication modes** (no merchant API key required):
  1. **Shopify Session Cookie *(recommended)*** — silently auto-renews the 10-day Smartrr portal HMAC signature whenever it is within 24 hours of expiry.
  2. **Portal Signature / `view-source:` HTML** — paste the source of `/pages/manage-subscriptions` (easy even from mobile Chrome) or manual `shopifyId` / `signature` / `exp`, with native HA Reauth prompts on expiry.
- **15 Sensors:** Subscription status, next billing date, estimated dispatch date (next Mon–Fri working day), estimated Royal Mail 48h delivery date, days until delivery, current coffee (with Storefront title, bag image & swap variants), frequency, subscription price (with subscriber savings & shipping), latest order (with tracking number & URL), **degas / peak brew status** (7d espresso / 5d filter), active subscription count, total orders, loyalty points (with redeemable rewards & estimated credit), lifetime spend, and diagnostic portal signature expiry.
- **4 Binary Sensors:** `subscription_active`, `subscription_paused`, `beans_ready_to_brew`, `delivery_upcoming_soon`.
- **Live Calendar Entity:** Shows upcoming billing dates, estimated dispatch, estimated Royal Mail 48h arrivals, degas-ready milestone, skipped/paused cycles, and past orders.
- **5 Action Buttons:** Refresh, Skip next delivery, Send now, Pause subscription, Resume subscription. *(Cancel is intentionally omitted to prevent accidental taps.)*
- **9 Domain Services:** `refresh_data`, `skip_delivery`, `unskip_delivery`, `pause_subscription`, `resume_subscription`, `send_now`, `set_next_date`, `change_frequency`, `swap_item`.
- **Configurable Options:** Polling interval, roast profile override (`auto` / `espresso` / `filter`), custom degas days, shipping working days, and calendar projection horizon.

### Custom Lovelace Card (`workshop-coffee-card`)
Auto-registered with Home Assistant on startup (no manual resource setup needed):
- Status badge, coffee bag thumbnail, coffee name, frequency, price, subscriber savings & loyalty credit badges
- Next Charge → Est. Dispatch → Est. Arrival timeline
- Degas / rest progress bar
- Upcoming deliveries with inline **Skip / Unskip** controls
- Recent orders list & Royal Mail tracking links
- Inline-confirmed **Send now**, **Reschedule**, **Frequency**, **Swap variant**, **Pause** (with optional resume date), **Resume**, **Refresh**, and **Open Portal** actions
- Full visual configuration editor

### Companion Streamable HTTP MCP Server (`workshop-coffee-mcp`)
Published to `ghcr.io/jordanrush1/ha-workshop-coffee:latest` on port `8105` (`/mcp` + `/health`):
- Read tools for status, subscriptions, upcoming deliveries, order history, selling plans, loyalty points & rewards, degas window, and addresses.
- Write tools for skip, unskip, pause, resume, send now, reschedule, change frequency, swap item, and runtime credential updates — **all defaulting to `confirm=False` dry-run previews**.
- Optional bearer auth (`WORKSHOP_COFFEE_MCP_API_TOKEN`) and DNS rebinding protection (`WORKSHOP_COFFEE_MCP_ALLOWED_HOSTS`).

---

## Installation (HACS / Home Assistant Marketplace)

1. Open **HACS / Marketplace** → **⋮** → **Custom repositories**.
2. Add `https://github.com/jordanrush1/ha-workshop-coffee` with category **Integration**.
3. Search for **Workshop Coffee**, click **Download**, and restart Home Assistant.
4. Go to **Settings → Devices & Services → Add Integration → Workshop Coffee**.

---

## How to Get Credentials

### Option 1: Shopify Session Cookie (Desktop — Recommended)
1. Log in at `https://workshopcoffee.com/pages/manage-subscriptions`.
2. Open browser DevTools (`F12`) → **Network** tab → reload the page.
3. Click the `manage-subscriptions` document request → **Request Headers** → copy the full `Cookie` value.
4. Paste it into the Home Assistant **Shopify session cookie** setup step (or set `WORKSHOP_COFFEE_COOKIE` for the MCP server).

### Option 2: Page Source / Signature (Works on Mobile Chrome)
1. Log in at `https://workshopcoffee.com/pages/manage-subscriptions`.
2. In the address bar, prepend `view-source:` so it reads:
   `view-source:https://workshopcoffee.com/pages/manage-subscriptions`
3. Find `smartrr.account.initialize` and copy the `validation: { ... }` block (or the whole HTML page).
4. Paste it into **Pasted page source / validation snippet**.

*(Note: Direct signatures expire every 10 days. Home Assistant will raise a Reauth notification when a new one is needed.)*

---

## Lovelace Dashboard Card

```yaml
type: custom:workshop-coffee-card
title: Workshop Coffee
show_degas: true
show_upcoming: true
show_latest_order: true
show_recent_orders: true
show_actions: true
max_upcoming: 4
```

You can also pair `calendar.workshop_coffee_schedule` with the native Calendar card or `calendar-card-pro`.

---

## Example Automation: Holiday Pause Reminder

```yaml
alias: Workshop Coffee - Alert before charge during Holiday Mode
trigger:
  - platform: time
    at: "09:00:00"
condition:
  - condition: state
    entity_id: input_boolean.holiday_mode
    state: "on"
  - condition: state
    entity_id: binary_sensor.workshop_coffee_subscription_active
    state: "on"
  - condition: template
    value_template: >
      {% set d = states('sensor.workshop_coffee_next_billing_date') %}
      {{ d not in ['unknown', 'unavailable'] and (as_datetime(d).date() - now().date()).days <= 2 }}
action:
  - action: notify.notify
    data:
      title: "Workshop Coffee charge in ≤2 days"
      message: "Holiday mode is active — consider pausing or skipping your next roast."
```

---

## Companion MCP Server (Docker)

```bash
docker run -d \
  --name mcp-workshop-coffee \
  -p 8105:8105 \
  -v /path/to/data:/data \
  -e WORKSHOP_COFFEE_COOKIE="your-shopify-cookie-header" \
  -e WORKSHOP_COFFEE_MCP_ALLOWED_HOSTS="127.0.0.1:*,localhost:*,mcp-workshop-coffee:*" \
  -e WORKSHOP_COFFEE_MCP_API_TOKEN="long-random-token" \
  ghcr.io/jordanrush1/ha-workshop-coffee:latest
```

---

## Local Development & Tests

```bash
python3 -m unittest discover -s tests -v
node --check custom_components/workshop_coffee/frontend/workshop-coffee-card.js
```

## License

MIT — see [LICENSE](LICENSE). Not affiliated with Workshop Coffee or Smartrr.
