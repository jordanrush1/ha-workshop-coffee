/**
 * Workshop Coffee Card for Home Assistant Lovelace
 * Custom element: <workshop-coffee-card>
 */

const WC_VERSION = "1.2.0";

function esc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function parseIsoDate(iso) {
  if (!iso) return null;
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso);
  return Number.isNaN(d.getTime()) ? null : d;
}

function formatDate(iso) {
  if (!iso) return "—";
  const d = parseIsoDate(iso);
  if (!d) return iso;
  return d.toLocaleDateString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
  });
}

function formatShortDate(iso) {
  if (!iso) return "—";
  const d = parseIsoDate(iso);
  if (!d) return iso;
  return d.toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
  });
}

function formatPrice(amount, currency = "GBP") {
  if (amount === null || amount === undefined || Number.isNaN(Number(amount))) {
    return "—";
  }
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency: currency || "GBP",
    }).format(Number(amount));
  } catch {
    return `${currency || "GBP"} ${Number(amount).toFixed(2)}`;
  }
}

function titleCaseStatus(value) {
  const s = String(value || "").trim().toLowerCase().replace(/_/g, " ");
  if (!s) return "—";
  return s.replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function statusBadgeClass(status) {
  const s = String(status || "").toLowerCase();
  if (s === "active") return "active";
  if (s === "paused") return "paused";
  if (s === "cancelled" || s === "expired" || s === "failed") return "danger";
  return "muted";
}

function degasBadgeInfo(degas) {
  if (!degas || degas.state === "unknown") {
    return { cls: "muted", label: "No date" };
  }
  if (degas.state === "resting") {
    return { cls: "resting", label: "Resting" };
  }
  if (degas.state === "peak") {
    return { cls: "peak", label: "Peak" };
  }
  return { cls: "aging", label: "Aging" };
}

function daysBetween(startIso, endIso) {
  const a = parseIsoDate(startIso);
  const b = parseIsoDate(endIso);
  if (!a || !b) return null;
  return Math.round((b.getTime() - a.getTime()) / 86400000);
}

function computeDegasMetrics(degas) {
  if (!degas || degas.state === "unknown") {
    return null;
  }
  const profileRaw = String(degas.roast_profile || "espresso").toLowerCase();
  const profile = profileRaw.charAt(0).toUpperCase() + profileRaw.slice(1);
  const restDays = Math.max(1, Number(degas.target_degas_days || 7));
  const sinceRoast = Math.max(0, Number(degas.days_since_roast ?? 0));
  const spanToPeakEnd = daysBetween(degas.roast_date, degas.peak_until_date);
  const peakEndDays =
    spanToPeakEnd !== null && spanToPeakEnd > restDays
      ? spanToPeakEnd
      : restDays + 21;
  const totalScale = peakEndDays + Math.max(7, Math.round(peakEndDays * 0.2));

  const restPct = Math.round((restDays / totalScale) * 1000) / 10;
  const peakPct = Math.round(((peakEndDays - restDays) / totalScale) * 1000) / 10;
  const agingPct = Math.max(0, Math.round((100 - restPct - peakPct) * 10) / 10);
  const markerPct = Math.max(0, Math.min(100, Math.round((sinceRoast / totalScale) * 1000) / 10));

  let summary = `${profile} · Day ${sinceRoast}`;
  if (degas.state === "resting") {
    const left = Math.max(0, Number(degas.days_until_ready ?? restDays - sinceRoast));
    summary = `${profile} · Ready in ${left}d (Day ${sinceRoast} of ${restDays})`;
  } else if (degas.state === "peak") {
    const daysLeft = Math.max(0, peakEndDays - sinceRoast);
    summary = `${profile} · Day ${sinceRoast} · ${daysLeft === 0 ? "Final peak day" : `${daysLeft}d left in peak`}`;
  } else {
    summary = `${profile} · Day ${sinceRoast} · Past peak window`;
  }

  return {
    summary,
    restPct,
    peakPct,
    agingPct,
    markerPct,
    state: degas.state,
    roastDate: degas.roast_date,
    readyDate: degas.ready_date,
    peakUntilDate: degas.peak_until_date,
  };
}

function findCurrentBagOrder(orders, latestOrder, degas) {
  if (degas && degas.roast_date && Array.isArray(orders)) {
    const match = orders.find(
      (o) =>
        o &&
        (o.roast_dispatch_date === degas.roast_date || o.order_date === degas.roast_date)
    );
    if (match) return match;
  }
  return latestOrder || (Array.isArray(orders) && orders.length ? orders[0] : null);
}

class WorkshopCoffeeCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._state = null;
    this._loading = false;
    this._busy = false;
    this._error = "";
    this._openPanel = ""; // "", "send", "pause", "reschedule", "frequency", "swap"
    this._pauseDate = "";
    this._nextDate = "";
    this._selectedPlan = "";
    this._selectedVariant = "";
    this._lastFetchMs = 0;
  }

  static getConfigElement() {
    return document.createElement("workshop-coffee-card-editor");
  }

  static getStubConfig() {
    return {
      title: "Workshop Coffee",
      show_upcoming: true,
      show_degas: true,
      show_latest_order: true,
      show_recent_orders: true,
      show_actions: true,
      max_upcoming: 4,
    };
  }

  setConfig(config) {
    this._config = {
      title: "Workshop Coffee",
      show_upcoming: true,
      show_degas: true,
      show_latest_order: true,
      show_recent_orders: true,
      show_actions: true,
      max_upcoming: 4,
      entry_id: "",
      ...config,
    };
    this._render();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    const now = Date.now();
    if (first || now - this._lastFetchMs > 60000) {
      this._fetchState();
    }
  }

  async _fetchState(force = false) {
    if (!this._hass || (this._loading && !force)) return;
    this._loading = true;
    this._lastFetchMs = Date.now();
    try {
      const msg = { type: "workshop_coffee/state" };
      if (this._config.entry_id) msg.entry_id = this._config.entry_id;
      const res = await this._hass.callWS(msg);
      this._state = res;
      this._error = "";
      const sub = res && res.primary_subscription;
      if (sub) {
        if (!this._nextDate && sub.next_billing_date) {
          this._nextDate = sub.next_billing_date;
        }
        if (!this._selectedPlan && sub.selling_plan_id) {
          this._selectedPlan = sub.selling_plan_id;
        }
        if (!this._selectedVariant && sub.primary_item && sub.primary_item.variant_gid) {
          this._selectedVariant = sub.primary_item.variant_gid;
        }
      }
    } catch (err) {
      this._error = (err && err.message) || "Unable to load Workshop Coffee state.";
    } finally {
      this._loading = false;
      this._render();
    }
  }

  async _callService(service, data = {}) {
    if (!this._hass || this._busy) return;
    this._busy = true;
    this._error = "";
    this._render();
    try {
      const payload = { ...data };
      if (this._config.entry_id) payload.entry_id = this._config.entry_id;
      await this._hass.callService("workshop_coffee", service, payload);
      this._openPanel = "";
      await new Promise((r) => setTimeout(r, 800));
      await this._fetchState(true);
    } catch (err) {
      this._error = (err && err.message) || `Failed calling ${service}`;
    } finally {
      this._busy = false;
      this._render();
    }
  }

  _togglePanel(name) {
    this._openPanel = this._openPanel === name ? "" : name;
    this._render();
  }

  _bindEvents() {
    const root = this.shadowRoot;
    if (!root) return;

    const on = (sel, ev, fn) => {
      root.querySelectorAll(sel).forEach((el) => el.addEventListener(ev, fn));
    };

    on("[data-action='refresh']", "click", () => this._callService("refresh_data"));
    on("[data-action='toggle-send-now']", "click", () => this._togglePanel("send"));
    on("[data-action='toggle-pause']", "click", () => this._togglePanel("pause"));
    on("[data-action='toggle-reschedule']", "click", () => this._togglePanel("reschedule"));
    on("[data-action='toggle-frequency']", "click", () => this._togglePanel("frequency"));
    on("[data-action='toggle-swap']", "click", () => this._togglePanel("swap"));
    on("[data-action='close-panel']", "click", () => {
      this._openPanel = "";
      this._render();
    });

    on("[data-action='confirm-send-now']", "click", () => this._callService("send_now"));
    on("[data-action='pause-date-input']", "input", (e) => {
      this._pauseDate = e.target.value;
    });
    on("[data-action='confirm-pause']", "click", () => {
      const data = {};
      if (this._pauseDate) data.unpause_date = this._pauseDate;
      this._callService("pause_subscription", data);
    });
    on("[data-action='resume']", "click", () => this._callService("resume_subscription"));

    on("[data-action='next-date-input']", "input", (e) => {
      this._nextDate = e.target.value;
    });
    on("[data-action='confirm-reschedule']", "click", () => {
      if (!this._nextDate) return;
      this._callService("set_next_date", { next_date: this._nextDate });
    });

    on("[data-action='plan-select']", "change", (e) => {
      this._selectedPlan = e.target.value;
    });
    on("[data-action='confirm-frequency']", "click", () => {
      if (!this._selectedPlan) return;
      this._callService("change_frequency", { selling_plan_id: this._selectedPlan });
    });

    on("[data-action='variant-select']", "change", (e) => {
      this._selectedVariant = e.target.value;
    });
    on("[data-action='confirm-swap']", "click", () => {
      const sub = this._state && this._state.primary_subscription;
      const item = sub && sub.primary_item;
      if (!sub || !item || !this._selectedVariant) return;
      this._callService("swap_item", {
        subscription_id: sub.id,
        line_item_id: item.id,
        variant_id: this._selectedVariant,
        quantity: item.quantity || 1,
        selling_plan_id: sub.selling_plan_id || undefined,
      });
    });

    on("[data-action='skip-date']", "click", (e) => {
      const btn = e.currentTarget;
      this._callService("skip_delivery", {
        subscription_id: btn.dataset.subId,
        delivery_date: btn.dataset.date,
      });
    });
    on("[data-action='unskip-date']", "click", (e) => {
      const btn = e.currentTarget;
      this._callService("unskip_delivery", {
        subscription_id: btn.dataset.subId,
        delivery_date: btn.dataset.date,
      });
    });
  }

  _render() {
    const st = this._state;
    const sub = st && st.primary_subscription;
    const primaryItem = sub && sub.primary_item;
    const degas = st && st.degas;
    const loyalty = st && st.loyalty;
    const orders = (st && st.orders) || [];
    const latestOrder = st && st.latest_order;
    const subPlans = (st && st.subscription_plans) || [];
    const siblingVariants = ((primaryItem && primaryItem.sibling_variants) || []).filter(
      (v) => v && v.available !== false
    );
    const portalUrl = (st && st.portal_url) || "https://workshopcoffee.com/pages/manage-subscriptions";
    const status = (st && st.overall_status) || "loading";
    const maxUpcoming = Math.max(1, Number(this._config.max_upcoming || 4));
    const upcoming = ((sub && sub.upcoming_deliveries) || []).slice(0, maxUpcoming);
    const isPaused = status === "paused";
    const degasMetrics = computeDegasMetrics(degas);
    const degasBadge = degasBadgeInfo(degas);
    const currentBagOrder = findCurrentBagOrder(orders, latestOrder, degas);
    const showRecent = this._config.show_recent_orders !== false && orders.length > 0;
    const recentOrders = showRecent ? orders.slice(0, 3) : [];
    const hasSavings = sub && Number(sub.subscriber_savings || 0) > 0;
    const hasLoyalty = loyalty && Number(loyalty.points || 0) > 0;
    const loyaltyCredit =
      hasLoyalty && Number(loyalty.estimated_credit_value || 0) > 0
        ? ` · ${formatPrice(loyalty.estimated_credit_value, loyalty.currency)} credit`
        : "";
    const thumbUrl = primaryItem && primaryItem.image_url ? primaryItem.image_url : "";
    const canChangeFreq = subPlans.length > 1;
    const canSwap = siblingVariants.length > 1;

    this.shadowRoot.innerHTML = `
      <style>
        :host {
          display: block;
          font-family: var(--paper-font-body1_-_font-family, system-ui, -apple-system, sans-serif);
        }
        ha-card {
          overflow: hidden;
          padding: 16px;
          background: var(--ha-card-background, var(--card-background-color, #fff));
          color: var(--primary-text-color, #1f1f1f);
          border-radius: var(--ha-card-border-radius, 12px);
        }
        .header {
          display: flex;
          justify-content: space-between;
          align-items: center;
          gap: 12px;
          margin-bottom: 14px;
        }
        .title-wrap {
          display: flex;
          align-items: center;
          gap: 10px;
          min-width: 0;
        }
        .icon-circle {
          width: 34px;
          height: 34px;
          border-radius: 10px;
          display: flex;
          align-items: center;
          justify-content: center;
          background: rgba(141, 91, 56, 0.14);
          color: #a46a3f;
          flex-shrink: 0;
        }
        .icon-circle ha-icon {
          --mdc-icon-size: 20px;
        }
        .title {
          font-size: 1.08rem;
          font-weight: 650;
          letter-spacing: -0.01em;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }
        .subtitle {
          font-size: 0.8rem;
          color: var(--secondary-text-color, #7a7a7a);
          margin-top: 1px;
        }
        .badge {
          padding: 4px 10px;
          border-radius: 999px;
          font-size: 0.7rem;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.05em;
          flex-shrink: 0;
          white-space: nowrap;
        }
        .badge.active,
        .badge.peak {
          background: rgba(34, 160, 88, 0.16);
          color: #2e9f5d;
        }
        .badge.paused,
        .badge.aging {
          background: rgba(217, 138, 18, 0.16);
          color: #d98a12;
        }
        .badge.resting {
          background: rgba(164, 106, 63, 0.18);
          color: #b57749;
        }
        .badge.danger {
          background: rgba(217, 64, 52, 0.16);
          color: #d95045;
        }
        .badge.muted {
          background: rgba(127, 127, 127, 0.14);
          color: var(--secondary-text-color, #888);
        }
        .eyebrow-row {
          display: flex;
          justify-content: space-between;
          align-items: center;
          gap: 8px;
          margin-bottom: 8px;
        }
        .eyebrow {
          font-size: 0.68rem;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.06em;
          color: var(--secondary-text-color, #888);
        }
        .order-tag {
          font-size: 0.72rem;
          font-weight: 600;
          color: var(--primary-text-color, #1f1f1f);
          opacity: 0.8;
          margin-left: 4px;
        }
        .subcard {
          border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.18));
          border-radius: 11px;
          padding: 12px;
          background: var(--secondary-background-color, rgba(127, 127, 127, 0.05));
        }
        .subcard + .subcard,
        .subcard + .section,
        .section + .subcard {
          margin-top: 12px;
        }
        .hero-top {
          display: flex;
          align-items: center;
          gap: 12px;
        }
        .thumb {
          width: 54px;
          height: 54px;
          object-fit: cover;
          border-radius: 9px;
          border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.16));
          background: var(--ha-card-background, #fff);
          flex-shrink: 0;
        }
        .hero-info {
          min-width: 0;
          flex: 1;
        }
        .coffee-name {
          font-size: 0.96rem;
          font-weight: 650;
          line-height: 1.25;
        }
        .meta {
          font-size: 0.8rem;
          color: var(--secondary-text-color, #888);
          margin-top: 2px;
        }
        .pill-row {
          display: flex;
          flex-wrap: wrap;
          gap: 6px;
          margin-top: 6px;
        }
        .pill {
          display: inline-flex;
          align-items: center;
          gap: 4px;
          padding: 2px 8px;
          border-radius: 999px;
          font-size: 0.71rem;
          font-weight: 600;
        }
        .pill.save {
          background: rgba(34, 160, 88, 0.15);
          color: #2e9f5d;
        }
        .pill.loyalty {
          background: rgba(147, 83, 211, 0.16);
          color: #9e6ce0;
        }
        .timeline {
          position: relative;
          display: grid;
          grid-template-columns: repeat(3, 1fr);
          gap: 8px;
          margin-top: 12px;
          padding-top: 10px;
          border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.14));
        }
        .timeline::before {
          content: "";
          position: absolute;
          top: 19px;
          left: 16.5%;
          right: 16.5%;
          height: 2px;
          background: var(--divider-color, rgba(127, 127, 127, 0.25));
          z-index: 0;
        }
        .step {
          position: relative;
          z-index: 1;
          text-align: center;
        }
        .step-dot {
          width: 8px;
          height: 8px;
          border-radius: 50%;
          margin: 5px auto 6px;
          background: var(--secondary-text-color, #888);
          border: 2px solid var(--secondary-background-color, var(--ha-card-background, #fff));
        }
        .step.arrival .step-dot {
          background: #2e9f5d;
        }
        .step-label {
          font-size: 0.65rem;
          text-transform: uppercase;
          letter-spacing: 0.05em;
          color: var(--secondary-text-color, #888);
        }
        .step-val {
          font-size: 0.82rem;
          font-weight: 650;
          margin-top: 2px;
        }
        .section {
          margin-top: 12px;
          padding-top: 12px;
          border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.14));
        }
        .section-title {
          font-size: 0.68rem;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.06em;
          color: var(--secondary-text-color, #888);
          margin-bottom: 6px;
        }
        .degas-summary {
          font-size: 0.84rem;
          font-weight: 500;
          color: var(--primary-text-color, #1f1f1f);
        }
        .degas-track-wrap {
          position: relative;
          margin: 12px 0 8px;
        }
        .degas-track {
          display: flex;
          height: 8px;
          border-radius: 999px;
          overflow: hidden;
          gap: 2px;
        }
        .seg {
          height: 100%;
          opacity: 0.35;
        }
        .seg.resting {
          background: #a46a3f;
          border-radius: 999px 0 0 999px;
        }
        .seg.peak {
          background: #2e9f5d;
        }
        .seg.aging {
          background: #d98a12;
          border-radius: 0 999px 999px 0;
        }
        .seg.active {
          opacity: 1;
        }
        .degas-marker {
          position: absolute;
          top: 50%;
          width: 14px;
          height: 14px;
          border-radius: 50%;
          transform: translate(-50%, -50%);
          border: 2.5px solid var(--ha-card-background, #fff);
          box-shadow: 0 1px 4px rgba(0, 0, 0, 0.3);
        }
        .degas-marker.resting { background: #a46a3f; }
        .degas-marker.peak { background: #2e9f5d; }
        .degas-marker.aging { background: #d98a12; }
        .degas-legend {
          display: grid;
          grid-template-columns: repeat(3, 1fr);
          gap: 6px;
          font-size: 0.72rem;
          color: var(--secondary-text-color, #888);
        }
        .degas-legend-item:nth-child(2) { text-align: center; }
        .degas-legend-item:nth-child(3) { text-align: right; }
        .degas-legend strong {
          display: block;
          font-size: 0.76rem;
          font-weight: 600;
          color: var(--primary-text-color, #1f1f1f);
          margin-top: 1px;
        }
        .row {
          display: flex;
          justify-content: space-between;
          align-items: center;
          gap: 8px;
          padding: 7px 0;
          border-bottom: 1px solid var(--divider-color, rgba(127, 127, 127, 0.1));
          font-size: 0.84rem;
        }
        .row:last-child { border-bottom: none; padding-bottom: 2px; }
        .row.skipped { opacity: 0.58; }
        .row.skipped .row-date { text-decoration: line-through; }
        .row-left {
          min-width: 0;
        }
        .row-right {
          display: flex;
          align-items: center;
          gap: 8px;
          flex-shrink: 0;
        }
        .order-status {
          display: inline-block;
          margin-left: 6px;
          padding: 1px 6px;
          border-radius: 999px;
          font-size: 0.67rem;
          font-weight: 600;
          background: rgba(127, 127, 127, 0.14);
          color: var(--secondary-text-color, #888);
        }
        .order-status.fulfilled {
          background: rgba(34, 160, 88, 0.14);
          color: #2e9f5d;
        }
        .actions {
          display: flex;
          flex-wrap: wrap;
          gap: 7px;
          margin-top: 14px;
          padding-top: 12px;
          border-top: 1px solid var(--divider-color, rgba(127, 127, 127, 0.14));
        }
        button, a.btn {
          appearance: none;
          border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.28));
          background: transparent;
          color: var(--primary-text-color, #1f1f1f);
          border-radius: 8px;
          padding: 6px 11px;
          font-size: 0.78rem;
          font-weight: 600;
          cursor: pointer;
          text-decoration: none;
          display: inline-flex;
          align-items: center;
          gap: 4px;
          transition: background 120ms ease, border-color 120ms ease;
        }
        button:hover:not(:disabled), a.btn:hover {
          background: rgba(127, 127, 127, 0.1);
        }
        button.primary {
          background: #223e36;
          color: #fff;
          border-color: #2f574b;
        }
        button.primary:hover:not(:disabled) {
          background: #2c5146;
        }
        button.warn {
          background: #c2780c;
          color: #fff;
          border-color: #c2780c;
        }
        button.small { padding: 3px 9px; font-size: 0.72rem; }
        button:disabled { opacity: 0.5; cursor: not-allowed; }
        .inline-box {
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          gap: 8px;
          margin-top: 10px;
          padding: 10px;
          border-radius: 9px;
          background: var(--secondary-background-color, rgba(127, 127, 127, 0.08));
          border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.16));
          font-size: 0.8rem;
        }
        .inline-box input[type="date"],
        .inline-box select {
          padding: 4px 8px;
          border-radius: 6px;
          border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.3));
          background: var(--ha-card-background, #fff);
          color: var(--primary-text-color, #1f1f1f);
        }
        .error {
          margin-bottom: 10px;
          padding: 8px 10px;
          border-radius: 8px;
          background: rgba(217, 64, 52, 0.14);
          color: #d95045;
          font-size: 0.8rem;
        }
      </style>
      <ha-card>
        <div class="header">
          <div class="title-wrap">
            <div class="icon-circle">
              <ha-icon icon="mdi:coffee"></ha-icon>
            </div>
            <div>
              <div class="title">${esc(this._config.title || "Workshop Coffee")}</div>
              <div class="subtitle">${
                sub ? esc(sub.frequency_label || "Subscription") : "Waiting for data…"
              }</div>
            </div>
          </div>
          <span class="badge ${statusBadgeClass(status)}">${esc(status)}</span>
        </div>

        ${this._error ? `<div class="error">${esc(this._error)}</div>` : ""}

        ${
          sub
            ? `
          <div class="subcard">
            <div class="eyebrow-row">
              <span class="eyebrow">Next Delivery</span>
              ${
                sub.unpause_date && isPaused
                  ? `<span class="meta">Resumes ${esc(formatShortDate(sub.unpause_date))}</span>`
                  : ""
              }
            </div>
            <div class="hero-top">
              ${thumbUrl ? `<img class="thumb" src="${esc(thumbUrl)}" alt="${esc(sub.summary_name)}" />` : ""}
              <div class="hero-info">
                <div class="coffee-name">${esc(sub.summary_name)}</div>
                <div class="meta">
                  <strong>${esc(formatPrice(sub.price, sub.currency))}</strong>
                  ${sub.shipping_method ? ` · ${esc(sub.shipping_method)}` : ""}
                </div>
                ${
                  hasSavings || hasLoyalty
                    ? `
                  <div class="pill-row">
                    ${
                      hasSavings
                        ? `<span class="pill save">Save ${esc(formatPrice(sub.subscriber_savings, sub.currency))}</span>`
                        : ""
                    }
                    ${
                      hasLoyalty
                        ? `<span class="pill loyalty">${esc(Number(loyalty.points).toLocaleString())} pts${esc(loyaltyCredit)}</span>`
                        : ""
                    }
                  </div>
                `
                    : ""
                }
              </div>
            </div>
            <div class="timeline">
              <div class="step">
                <div class="step-dot"></div>
                <div class="step-label">Charge</div>
                <div class="step-val">${esc(formatShortDate(st.next_billing_date))}</div>
              </div>
              <div class="step">
                <div class="step-dot"></div>
                <div class="step-label">Est. Dispatch</div>
                <div class="step-val">${esc(formatShortDate(st.next_dispatch_date))}</div>
              </div>
              <div class="step arrival">
                <div class="step-dot"></div>
                <div class="step-label">Est. Arrival</div>
                <div class="step-val">${esc(formatShortDate(st.next_estimated_delivery_date))}</div>
              </div>
            </div>
          </div>
        `
            : `<div class="meta">No active Workshop Coffee subscription data loaded yet.</div>`
        }

        ${
          this._config.show_upcoming && upcoming.length
            ? `
          <div class="section">
            <div class="section-title">Upcoming Schedule</div>
            ${upcoming
              .map(
                (occ) => `
              <div class="row ${esc(occ.status)}">
                <div class="row-left">
                  <span class="row-date"><strong>${esc(formatDate(occ.billing_date))}</strong></span>
                  <span class="meta"> → est. ${esc(formatShortDate(occ.estimated_delivery_date))}</span>
                </div>
                ${
                  occ.status === "skipped"
                    ? `<button class="small" data-action="unskip-date" data-sub-id="${esc(sub.id)}" data-date="${esc(occ.billing_datetime)}" ${this._busy ? "disabled" : ""}>Unskip</button>`
                    : occ.status === "scheduled"
                      ? `<button class="small" data-action="skip-date" data-sub-id="${esc(sub.id)}" data-date="${esc(occ.billing_datetime)}" ${this._busy ? "disabled" : ""}>Skip</button>`
                      : `<span class="badge muted">${esc(occ.status)}</span>`
                }
              </div>
            `
              )
              .join("")}
          </div>
        `
            : ""
        }

        ${
          this._config.show_degas && degas
            ? `
          <div class="subcard" style="margin-top: 12px;">
            <div class="eyebrow-row">
              <div>
                <span class="eyebrow">Current Bag</span>
                ${
                  currentBagOrder && currentBagOrder.name
                    ? `<span class="order-tag">${esc(currentBagOrder.name)}</span>`
                    : ""
                }
              </div>
              <span class="badge ${esc(degasBadge.cls)}">${esc(degasBadge.label)}</span>
            </div>
            ${
              degasMetrics
                ? `
              <div class="degas-summary">${esc(degasMetrics.summary)}</div>
              <div class="degas-track-wrap">
                <div class="degas-track">
                  <div class="seg resting ${degasMetrics.state === "resting" ? "active" : ""}" style="width:${degasMetrics.restPct}%"></div>
                  <div class="seg peak ${degasMetrics.state === "peak" ? "active" : ""}" style="width:${degasMetrics.peakPct}%"></div>
                  <div class="seg aging ${degasMetrics.state === "aging" ? "active" : ""}" style="width:${degasMetrics.agingPct}%"></div>
                </div>
                <div class="degas-marker ${esc(degasMetrics.state)}" style="left:${degasMetrics.markerPct}%"></div>
              </div>
              <div class="degas-legend">
                <div class="degas-legend-item">Roasted<strong>${esc(formatShortDate(degasMetrics.roastDate))}</strong></div>
                <div class="degas-legend-item">Ready<strong>${esc(formatShortDate(degasMetrics.readyDate))}</strong></div>
                <div class="degas-legend-item">Peak until<strong>${esc(formatShortDate(degasMetrics.peakUntilDate))}</strong></div>
              </div>
            `
                : `<div class="meta">No roast date available yet for your last order.</div>`
            }
          </div>
        `
            : ""
        }

        ${
          showRecent
            ? `
          <div class="section">
            <div class="section-title">Recent Orders</div>
            ${recentOrders
              .map(
                (o) => `
              <div class="row">
                <div class="row-left">
                  <strong>${esc(o.name)}</strong>
                  <span class="meta"> · ${esc(formatShortDate(o.order_date))}</span>
                  <span class="order-status ${String(o.fulfillment_status || "").toLowerCase() === "fulfilled" ? "fulfilled" : ""}">${esc(titleCaseStatus(o.fulfillment_status))}</span>
                </div>
                <div class="row-right">
                  <span class="meta">${esc(formatPrice(o.total_price, o.currency))}</span>
                  ${
                    o.tracking_url
                      ? `<a class="btn small" href="${esc(o.tracking_url)}" target="_blank" rel="noopener noreferrer">Track</a>`
                      : ""
                  }
                </div>
              </div>
            `
              )
              .join("")}
          </div>
        `
            : this._config.show_latest_order && latestOrder
              ? `
          <div class="section">
            <div class="section-title">Latest Order</div>
            <div class="row">
              <div class="row-left">
                <strong>${esc(latestOrder.name)}</strong>
                <span class="meta"> · ${esc(formatShortDate(latestOrder.order_date))}</span>
                <span class="order-status ${String(latestOrder.fulfillment_status || "").toLowerCase() === "fulfilled" ? "fulfilled" : ""}">${esc(titleCaseStatus(latestOrder.fulfillment_status))}</span>
              </div>
              ${
                latestOrder.tracking_url
                  ? `<a class="btn small" href="${esc(latestOrder.tracking_url)}" target="_blank" rel="noopener noreferrer">Track</a>`
                  : `<span class="meta">${esc(formatPrice(latestOrder.total_price, latestOrder.currency))}</span>`
              }
            </div>
          </div>
        `
              : ""
        }

        ${
          this._config.show_actions
            ? `
          <div class="actions">
            ${
              isPaused
                ? `<button class="primary" data-action="resume" ${this._busy ? "disabled" : ""}>Resume</button>`
                : `
                <button class="primary" data-action="toggle-send-now" ${this._busy || !sub ? "disabled" : ""}>Send now</button>
                <button data-action="toggle-reschedule" ${this._busy || !sub ? "disabled" : ""}>Reschedule</button>
                ${canChangeFreq ? `<button data-action="toggle-frequency" ${this._busy || !sub ? "disabled" : ""}>Frequency</button>` : ""}
                ${canSwap ? `<button data-action="toggle-swap" ${this._busy || !sub ? "disabled" : ""}>Swap</button>` : ""}
                <button data-action="toggle-pause" ${this._busy || !sub ? "disabled" : ""}>Pause</button>
              `
            }
            <button data-action="refresh" ${this._busy ? "disabled" : ""}>Refresh</button>
            <a class="btn" href="${esc(portalUrl)}" target="_blank" rel="noopener noreferrer">Portal</a>
          </div>
          ${
            this._openPanel === "send"
              ? `
            <div class="inline-box">
              <span>Trigger an immediate roast &amp; charge now?</span>
              <button class="warn small" data-action="confirm-send-now" ${this._busy ? "disabled" : ""}>Confirm send</button>
              <button class="small" data-action="close-panel">Cancel</button>
            </div>
          `
              : ""
          }
          ${
            this._openPanel === "pause"
              ? `
            <div class="inline-box">
              <label>Resume on (optional): <input type="date" data-action="pause-date-input" value="${esc(this._pauseDate)}" /></label>
              <button class="warn small" data-action="confirm-pause" ${this._busy ? "disabled" : ""}>Confirm pause</button>
              <button class="small" data-action="close-panel">Cancel</button>
            </div>
          `
              : ""
          }
          ${
            this._openPanel === "reschedule"
              ? `
            <div class="inline-box">
              <label>Next billing date: <input type="date" data-action="next-date-input" value="${esc(this._nextDate)}" /></label>
              <button class="warn small" data-action="confirm-reschedule" ${this._busy ? "disabled" : ""}>Update date</button>
              <button class="small" data-action="close-panel">Cancel</button>
            </div>
          `
              : ""
          }
          ${
            this._openPanel === "frequency"
              ? `
            <div class="inline-box">
              <label>Cadence:
                <select data-action="plan-select">
                  ${subPlans
                    .map(
                      (p) =>
                        `<option value="${esc(p.gid)}" ${p.gid === this._selectedPlan ? "selected" : ""}>${esc(p.name)}</option>`
                    )
                    .join("")}
                </select>
              </label>
              <button class="warn small" data-action="confirm-frequency" ${this._busy ? "disabled" : ""}>Update</button>
              <button class="small" data-action="close-panel">Cancel</button>
            </div>
          `
              : ""
          }
          ${
            this._openPanel === "swap"
              ? `
            <div class="inline-box">
              <label>Variant:
                <select data-action="variant-select">
                  ${siblingVariants
                    .map(
                      (v) =>
                        `<option value="${esc(v.id)}" ${v.id === this._selectedVariant ? "selected" : ""}>${esc(v.title)}${v.price !== null && v.price !== undefined ? ` (${esc(formatPrice(v.price, v.currency))})` : ""}</option>`
                    )
                    .join("")}
                </select>
              </label>
              <button class="warn small" data-action="confirm-swap" ${this._busy ? "disabled" : ""}>Swap</button>
              <button class="small" data-action="close-panel">Cancel</button>
            </div>
          `
              : ""
          }
        `
            : ""
        }
      </ha-card>
    `;
    this._bindEvents();
  }

  getCardSize() {
    return 6;
  }
}

class WorkshopCoffeeCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
  }

  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  _emit(key, value) {
    const next = { ...this._config, [key]: value };
    this._config = next;
    this.dispatchEvent(
      new CustomEvent("config-changed", {
        detail: { config: next },
        bubbles: true,
        composed: true,
      })
    );
  }

  _render() {
    const c = this._config;
    this.shadowRoot.innerHTML = `
      <style>
        .grid { display: grid; gap: 10px; font-family: system-ui, sans-serif; font-size: 14px; }
        label { display: flex; flex-direction: column; gap: 4px; }
        label.check { flex-direction: row; align-items: center; gap: 8px; }
        input[type="text"], input[type="number"] { padding: 6px 8px; border-radius: 6px; border: 1px solid #ccc; }
      </style>
      <div class="grid">
        <label>Title <input type="text" id="title" value="${esc(c.title || "Workshop Coffee")}" /></label>
        <label>Max upcoming deliveries <input type="number" id="max_upcoming" min="1" max="12" value="${esc(c.max_upcoming ?? 4)}" /></label>
        <label>Config entry ID (optional) <input type="text" id="entry_id" value="${esc(c.entry_id || "")}" /></label>
        <label class="check"><input type="checkbox" id="show_degas" ${c.show_degas !== false ? "checked" : ""} /> Show current bag degas window</label>
        <label class="check"><input type="checkbox" id="show_upcoming" ${c.show_upcoming !== false ? "checked" : ""} /> Show upcoming deliveries</label>
        <label class="check"><input type="checkbox" id="show_latest_order" ${c.show_latest_order !== false ? "checked" : ""} /> Show latest order &amp; tracking</label>
        <label class="check"><input type="checkbox" id="show_recent_orders" ${c.show_recent_orders !== false ? "checked" : ""} /> Show recent orders list</label>
        <label class="check"><input type="checkbox" id="show_actions" ${c.show_actions !== false ? "checked" : ""} /> Show action buttons</label>
      </div>
    `;
    const q = (id) => this.shadowRoot.getElementById(id);
    q("title").addEventListener("change", (e) => this._emit("title", e.target.value));
    q("max_upcoming").addEventListener("change", (e) => this._emit("max_upcoming", Number(e.target.value || 4)));
    q("entry_id").addEventListener("change", (e) => this._emit("entry_id", e.target.value.trim()));
    q("show_degas").addEventListener("change", (e) => this._emit("show_degas", e.target.checked));
    q("show_upcoming").addEventListener("change", (e) => this._emit("show_upcoming", e.target.checked));
    q("show_latest_order").addEventListener("change", (e) => this._emit("show_latest_order", e.target.checked));
    q("show_recent_orders").addEventListener("change", (e) => this._emit("show_recent_orders", e.target.checked));
    q("show_actions").addEventListener("change", (e) => this._emit("show_actions", e.target.checked));
  }
}

if (!customElements.get("workshop-coffee-card")) {
  customElements.define("workshop-coffee-card", WorkshopCoffeeCard);
}
if (!customElements.get("workshop-coffee-card-editor")) {
  customElements.define("workshop-coffee-card-editor", WorkshopCoffeeCardEditor);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((card) => card.type === "workshop-coffee-card")) {
  window.customCards.push({
    type: "workshop-coffee-card",
    name: "Workshop Coffee Card",
    description: `Subscription overview, Royal Mail delivery timeline, current bag degas window, loyalty points, and quick actions (v${WC_VERSION}).`,
    preview: true,
  });
}
