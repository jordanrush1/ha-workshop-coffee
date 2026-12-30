/**
 * Workshop Coffee Card for Home Assistant Lovelace
 * Custom element: <workshop-coffee-card>
 */

const WC_VERSION = "1.1.0";

function esc(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatDate(iso) {
  if (!iso) return "—";
  const d = new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(undefined, {
    weekday: "short",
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

function statusBadgeClass(status) {
  const s = String(status || "").toLowerCase();
  if (s === "active") return "active";
  if (s === "paused") return "paused";
  if (s === "cancelled" || s === "expired" || s === "failed") return "danger";
  return "muted";
}

function degasLabel(degas) {
  if (!degas || degas.state === "unknown") return "No roast date yet";
  const profile = (degas.roast_profile || "espresso").toUpperCase();
  if (degas.state === "resting") {
    const left = degas.days_until_ready ?? 0;
    return `${profile} resting · ready in ${left}d (${formatDate(degas.ready_date)})`;
  }
  if (degas.state === "peak") {
    return `${profile} at peak flavour · Day ${degas.days_since_roast ?? 0}`;
  }
  return `${profile} aging · Day ${degas.days_since_roast ?? 0}`;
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
    const degasPct =
      degas && degas.target_degas_days > 0 && degas.days_since_roast !== null
        ? Math.max(0, Math.min(100, Math.round((degas.days_since_roast / degas.target_degas_days) * 100)))
        : 0;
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
          margin-bottom: 12px;
        }
        .title-wrap {
          display: flex;
          align-items: center;
          gap: 10px;
          min-width: 0;
        }
        .title {
          font-size: 1.15rem;
          font-weight: 650;
          letter-spacing: -0.01em;
          white-space: nowrap;
          overflow: hidden;
          text-overflow: ellipsis;
        }
        .subtitle {
          font-size: 0.85rem;
          color: var(--secondary-text-color, #6b6b6b);
          margin-top: 2px;
        }
        .badge {
          padding: 4px 10px;
          border-radius: 999px;
          font-size: 0.72rem;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.04em;
          flex-shrink: 0;
        }
        .badge.active { background: #e6f4ea; color: #1b6b3a; }
        .badge.paused { background: #fef3d6; color: #8a5a00; }
        .badge.danger { background: #fce8e6; color: #a52714; }
        .badge.muted { background: var(--secondary-background-color, #efefef); color: var(--secondary-text-color, #555); }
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
          font-size: 0.73rem;
          font-weight: 600;
        }
        .pill.save { background: #e6f4ea; color: #1b6b3a; }
        .pill.loyalty { background: #f3e8fd; color: #6b21a8; }
        .hero {
          border: 1px solid var(--divider-color, rgba(0, 0, 0, 0.08));
          border-radius: 10px;
          padding: 12px;
          margin-bottom: 12px;
          background: var(--secondary-background-color, rgba(127, 127, 127, 0.05));
        }
        .hero-top {
          display: flex;
          align-items: center;
          gap: 12px;
        }
        .thumb {
          width: 58px;
          height: 58px;
          object-fit: cover;
          border-radius: 8px;
          border: 1px solid var(--divider-color, rgba(0, 0, 0, 0.08));
          background: var(--ha-card-background, #fff);
          flex-shrink: 0;
        }
        .hero-info {
          min-width: 0;
          flex: 1;
        }
        .coffee-name {
          font-size: 1rem;
          font-weight: 600;
        }
        .meta {
          font-size: 0.84rem;
          color: var(--secondary-text-color, #6b6b6b);
          margin-top: 3px;
        }
        .timeline {
          display: grid;
          grid-template-columns: repeat(3, 1fr);
          gap: 8px;
          margin-top: 12px;
        }
        .step {
          background: var(--ha-card-background, var(--card-background-color, #fff));
          border: 1px solid var(--divider-color, rgba(0, 0, 0, 0.07));
          border-radius: 8px;
          padding: 8px;
          text-align: center;
        }
        .step-label {
          font-size: 0.68rem;
          text-transform: uppercase;
          letter-spacing: 0.04em;
          color: var(--secondary-text-color, #6b6b6b);
        }
        .step-val {
          font-size: 0.86rem;
          font-weight: 600;
          margin-top: 3px;
        }
        .section {
          margin-top: 12px;
          padding-top: 12px;
          border-top: 1px solid var(--divider-color, rgba(0, 0, 0, 0.08));
        }
        .section-title {
          font-size: 0.74rem;
          font-weight: 700;
          text-transform: uppercase;
          letter-spacing: 0.05em;
          color: var(--secondary-text-color, #6b6b6b);
          margin-bottom: 8px;
        }
        .degas-bar {
          height: 6px;
          background: var(--divider-color, rgba(0, 0, 0, 0.1));
          border-radius: 999px;
          overflow: hidden;
          margin-top: 6px;
        }
        .degas-fill {
          height: 100%;
          border-radius: 999px;
          background: #7c4d2b;
        }
        .degas-fill.peak { background: #1e8e3e; }
        .degas-fill.aging { background: #b26b00; }
        .row {
          display: flex;
          justify-content: space-between;
          align-items: center;
          gap: 8px;
          padding: 6px 0;
          border-bottom: 1px solid var(--divider-color, rgba(0, 0, 0, 0.05));
          font-size: 0.86rem;
        }
        .row:last-child { border-bottom: none; }
        .row.skipped { opacity: 0.65; }
        .row.skipped .row-date { text-decoration: line-through; }
        .row-right {
          display: flex;
          align-items: center;
          gap: 8px;
          flex-shrink: 0;
        }
        .actions {
          display: flex;
          flex-wrap: wrap;
          gap: 8px;
          margin-top: 12px;
        }
        button, a.btn {
          appearance: none;
          border: 1px solid var(--divider-color, rgba(0, 0, 0, 0.16));
          background: var(--ha-card-background, var(--card-background-color, #fff));
          color: var(--primary-text-color, #1f1f1f);
          border-radius: 8px;
          padding: 6px 12px;
          font-size: 0.8rem;
          font-weight: 600;
          cursor: pointer;
          text-decoration: none;
          display: inline-flex;
          align-items: center;
          gap: 4px;
        }
        button.primary {
          background: #223e36;
          color: #fff;
          border-color: #223e36;
        }
        button.warn {
          background: #b26b00;
          color: #fff;
          border-color: #b26b00;
        }
        button.small { padding: 3px 9px; font-size: 0.74rem; }
        button:disabled { opacity: 0.5; cursor: not-allowed; }
        .inline-box {
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          gap: 8px;
          margin-top: 10px;
          padding: 10px;
          border-radius: 8px;
          background: var(--secondary-background-color, rgba(127, 127, 127, 0.08));
          font-size: 0.82rem;
        }
        .inline-box input[type="date"],
        .inline-box select {
          padding: 4px 8px;
          border-radius: 6px;
          border: 1px solid var(--divider-color, rgba(0, 0, 0, 0.2));
          background: var(--ha-card-background, #fff);
          color: var(--primary-text-color, #1f1f1f);
        }
        .error {
          margin-bottom: 10px;
          padding: 8px 10px;
          border-radius: 8px;
          background: #fce8e6;
          color: #a52714;
          font-size: 0.82rem;
        }
      </style>
      <ha-card>
        <div class="header">
          <div class="title-wrap">
            <ha-icon icon="mdi:coffee"></ha-icon>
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
          <div class="hero">
            <div class="hero-top">
              ${thumbUrl ? `<img class="thumb" src="${esc(thumbUrl)}" alt="${esc(sub.summary_name)}" />` : ""}
              <div class="hero-info">
                <div class="coffee-name">${esc(sub.summary_name)}</div>
                <div class="meta">
                  <strong>${esc(formatPrice(sub.price, sub.currency))}</strong>
                  ${sub.shipping_method ? ` · ${esc(sub.shipping_method)}` : ""}
                  ${sub.unpause_date && isPaused ? ` · Resumes ${esc(formatDate(sub.unpause_date))}` : ""}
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
                <div class="step-label">Next Charge</div>
                <div class="step-val">${esc(formatDate(st.next_billing_date))}</div>
              </div>
              <div class="step">
                <div class="step-label">Est. Dispatch</div>
                <div class="step-val">${esc(formatDate(st.next_dispatch_date))}</div>
              </div>
              <div class="step">
                <div class="step-label">Est. Arrival</div>
                <div class="step-val">${esc(formatDate(st.next_estimated_delivery_date))}</div>
              </div>
            </div>
          </div>
        `
            : `<div class="meta">No active Workshop Coffee subscription data loaded yet.</div>`
        }

        ${
          this._config.show_degas && degas
            ? `
          <div class="section">
            <div class="section-title">Rest &amp; Degas Window</div>
            <div class="meta">${esc(degasLabel(degas))}</div>
            ${
              degas.state !== "unknown"
                ? `<div class="degas-bar"><div class="degas-fill ${esc(degas.state)}" style="width:${degasPct}%"></div></div>`
                : ""
            }
          </div>
        `
            : ""
        }

        ${
          this._config.show_upcoming && upcoming.length
            ? `
          <div class="section">
            <div class="section-title">Upcoming Deliveries</div>
            ${upcoming
              .map(
                (occ) => `
              <div class="row ${esc(occ.status)}">
                <div>
                  <span class="row-date"><strong>${esc(formatDate(occ.billing_date))}</strong></span>
                  <span class="meta"> → est. ${esc(formatDate(occ.estimated_delivery_date))}</span>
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
          showRecent
            ? `
          <div class="section">
            <div class="section-title">Recent Orders</div>
            ${recentOrders
              .map(
                (o) => `
              <div class="row">
                <div>
                  <strong>${esc(o.name)}</strong>
                  <span class="meta"> · ${esc(formatDate(o.order_date))} · ${esc(o.fulfillment_status)}</span>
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
              <div>
                <strong>${esc(latestOrder.name)}</strong>
                <span class="meta"> · ${esc(formatDate(latestOrder.order_date))} · ${esc(latestOrder.fulfillment_status)}</span>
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
        <label class="check"><input type="checkbox" id="show_degas" ${c.show_degas !== false ? "checked" : ""} /> Show degas / rest window</label>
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
    description: `Subscription overview, Royal Mail delivery timeline, degas window, loyalty points, and quick actions (v${WC_VERSION}).`,
    preview: true,
  });
}
