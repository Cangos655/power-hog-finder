/**
 * Power Hog Finder card – ranks your devices by electricity cost.
 *
 * Config (all optional, the card finds the integration's sensor itself):
 *   type: custom:power-hog-finder-card
 *   title: "Power hogs"
 *   period: month        # day | month | year
 *   rows: 5              # rows shown before "Show more"
 *   entity: sensor.power_hog_finder_total_cost_per_month  # only needed with two entries
 */

const CARD_VERSION = "0.1.0";
const CALC_LINK = "https://smartlifenow.de/";
const SETUP_LINK = "/config/integrations/integration/power_hog_finder";

const TEXT = {
  en: {
    title: "Power hogs",
    day: "Day", month: "Month", year: "Year",
    per_day: "per day", per_month: "per month", per_year: "per year",
    period_group: "Period",
    total: "All devices",
    share: "of the total",
    show_more: (n) => `Show ${n} more`,
    show_less: "Show less",
    not_set_up: "Power Hog Finder is not set up yet.",
    set_up: "Set up",
    no_devices: "No device added yet. Add your smart plugs to see which device costs the most.",
    add_device: "Add device",
    collecting: "Collecting data. The first values appear within an hour after a device has been added.",
    unavailable: "The cost data is not available right now.",
    retry: "Try again",
    basis: (days, price) => `Average of the last ${days} days · ${price}`,
    dynamic: "dynamic price",
    per_kwh: "/kWh",
    more_calcs: "More electricity calculators: smartlifenow.de",
    zero: "No consumption measured",
    days_data: (d) => `based on ${d} ${d === 1 ? "day" : "days"} so far`,
  },
  de: {
    title: "Stromfresser",
    day: "Tag", month: "Monat", year: "Jahr",
    per_day: "pro Tag", per_month: "pro Monat", per_year: "pro Jahr",
    period_group: "Zeitraum",
    total: "Alle Geräte",
    share: "vom Gesamten",
    show_more: (n) => `${n} weitere zeigen`,
    show_less: "Weniger zeigen",
    not_set_up: "Power Hog Finder ist noch nicht eingerichtet.",
    set_up: "Einrichten",
    no_devices: "Noch kein Gerät hinzugefügt. Füge deine Steckdosen hinzu, um zu sehen, welches Gerät am meisten kostet.",
    add_device: "Gerät hinzufügen",
    collecting: "Daten werden gesammelt. Die ersten Werte erscheinen spätestens eine Stunde nach dem Hinzufügen eines Geräts.",
    unavailable: "Die Kostendaten sind gerade nicht verfügbar.",
    retry: "Erneut versuchen",
    basis: (days, price) => `Durchschnitt der letzten ${days} Tage · ${price}`,
    dynamic: "dynamischer Preis",
    per_kwh: "/kWh",
    more_calcs: "Mehr Stromrechner: smartlifenow.de",
    zero: "Kein Verbrauch gemessen",
    days_data: (d) => `bisher aus ${d} ${d === 1 ? "Tag" : "Tagen"}`,
  },
};

const PERIODS = ["day", "month", "year"];

class PowerHogFinderCard extends HTMLElement {
  static getStubConfig() {
    return { period: "month", rows: 5 };
  }

  static getConfigForm() {
    // No entity field: the card finds the integration's overview sensor on
    // its own. Picking a device sensor there emptied the card (29.11.).
    const de = (document.documentElement.lang || navigator.language || "en").startsWith("de");
    const labels = de
      ? { title: "Titel", period: "Zeitraum beim Öffnen", rows: "Zeilen vor „weitere zeigen“" }
      : { title: "Title", period: "Period when opened", rows: "Rows before \"Show more\"" };
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        {
          name: "period",
          selector: {
            select: {
              mode: "dropdown",
              options: [
                { value: "day", label: de ? "Tag" : "Day" },
                { value: "month", label: de ? "Monat" : "Month" },
                { value: "year", label: de ? "Jahr" : "Year" },
              ],
            },
          },
        },
        { name: "rows", selector: { number: { min: 1, max: 30, mode: "box" } } },
      ],
      computeLabel: (schema) => labels[schema.name] || schema.name,
    };
  }

  setConfig(config) {
    const period = PERIODS.includes(config?.period) ? config.period : "month";
    this._config = { rows: 5, ...config, period };
    this._period = period;
    this._expanded = false;
    this._sig = null;
    this._render(true);
  }

  set hass(hass) {
    this._hass = hass;
    this._render(false);
  }

  getCardSize() {
    return 3 + Math.min(this._config?.rows ?? 5, 8);
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  /* ---------- helpers ---------- */

  get _t() {
    const lang = (this._hass?.locale?.language || this._hass?.language || "en").split("-")[0];
    return TEXT[lang] || TEXT.en;
  }

  _findEntity() {
    const states = this._hass?.states || {};
    // An entity set in the config only counts when it is the overview sensor
    // (it carries the ranking); anything else falls back to the search.
    const configured = this._config?.entity;
    if (configured && states[configured]?.attributes?.power_hog_finder === true) return configured;
    const byAttr = Object.keys(states).find(
      (id) => id.startsWith("sensor.") && states[id].attributes?.power_hog_finder === true
    );
    if (byAttr) return byAttr;
    // Unavailable entities lose their attributes: fall back to the registry.
    const entities = this._hass?.entities || {};
    return Object.keys(entities).find(
      (id) => entities[id].platform === "power_hog_finder"
        && entities[id].translation_key === "total_month" && states[id]
    ) || null;
  }

  _money(value, currency) {
    const lang = this._hass?.locale?.language || this._hass?.language || "en";
    const digits = Math.abs(value) < 10 ? 2 : Math.abs(value) < 1000 ? 2 : 0;
    try {
      return new Intl.NumberFormat(lang, {
        style: "currency",
        currency: currency || "EUR",
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      }).format(value);
    } catch (e) {
      return `${value.toFixed(2)} ${currency || ""}`;
    }
  }

  _price(perKwh, currency) {
    // Electricity prices read better in cents for euro users (32,15 ct/kWh).
    if (!currency || currency === "EUR") {
      const lang = this._hass?.locale?.language || this._hass?.language || "en";
      const ct = new Intl.NumberFormat(lang, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
        .format(perKwh * 100);
      return `${ct} ct${this._t.per_kwh}`;
    }
    return `${this._money(perKwh, currency)}${this._t.per_kwh}`;
  }

  _pct(value) {
    const lang = this._hass?.locale?.language || this._hass?.language || "en";
    return new Intl.NumberFormat(lang, { maximumFractionDigits: value < 10 ? 1 : 0 }).format(value) + " %";
  }

  _esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    })[c]);
  }

  /* ---------- render ---------- */

  _render(force) {
    if (!this._config) return;
    if (!this.shadowRoot) {
      this.attachShadow({ mode: "open" });
    }
    if (!this._hass) return;

    const entityId = this._findEntity();
    const stateObj = entityId ? this._hass.states[entityId] : null;
    // Only re-render when the data, language or view actually changed.
    const sig = JSON.stringify([
      stateObj?.state, stateObj?.attributes?.calculated_at, stateObj?.attributes?.devices,
      this._period, this._expanded, this._hass.locale?.language, this._hass.language,
    ]);
    if (!force && sig === this._sig) return;
    this._sig = sig;

    const t = this._t;
    const title = this._esc(this._config.title || t.title);
    let body;

    if (!stateObj) {
      body = this._message(t.not_set_up, t.set_up, SETUP_LINK);
    } else if (stateObj.state === "unavailable") {
      body = this._message(t.unavailable, t.retry, null, entityId);
    } else {
      const a = stateObj.attributes;
      const devices = Array.isArray(a.devices) ? a.devices : [];
      if (!devices.length) {
        body = a.configured_devices
          ? this._message(t.collecting)
          : this._message(t.no_devices, t.add_device, SETUP_LINK);
      } else {
        body = this._ranking(devices, a);
      }
    }

    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <ha-card>
        <div class="head">
          <h2 class="title">${title}</h2>
        </div>
        ${body}
      </ha-card>`;
    this._bind(entityId);
  }

  _message(text, buttonLabel, link, retryEntity) {
    let button = "";
    if (buttonLabel && link) {
      button = `<a class="btn" href="${link}" data-nav="${link}">${this._esc(buttonLabel)}</a>`;
    } else if (buttonLabel && retryEntity) {
      button = `<button class="btn" data-retry="${this._esc(retryEntity)}">${this._esc(buttonLabel)}</button>`;
    }
    return `<div class="empty"><p>${this._esc(text)}</p>${button}</div>`;
  }

  _ranking(devices, a) {
    const t = this._t;
    const p = this._period;
    const key = `cost_${p}`;
    const currency = a.currency;
    const total = devices.reduce((s, d) => s + (d[key] || 0), 0);
    const top = Math.max(...devices.map((d) => d[key] || 0), 0);
    const withCost = devices.filter((d) => (d[key] || 0) > 0);
    const zero = devices.filter((d) => !((d[key] || 0) > 0));
    const ordered = [...withCost, ...zero];
    const rows = Math.max(1, Number(this._config.rows) || 5);
    const visible = this._expanded ? ordered : ordered.slice(0, rows);
    const hidden = ordered.length - visible.length;

    const toggle = PERIODS.map((id) => `
      <button type="button" class="seg" role="radio" aria-checked="${id === p}"
        data-period="${id}">${this._esc(t[id])}</button>`).join("");

    const list = visible.map((d) => {
      const value = d[key] || 0;
      const isZero = !(value > 0);
      const width = top > 0 && !isZero ? Math.max(2, (value / top) * 100) : 0;
      const days = Math.floor((d.data_hours || 0) / 24);
      // Only mention a short history when at least a full day is missing.
      const young = d.data_hours && d.data_hours < ((a.window_days || 7) - 1) * 24;
      const note = isZero
        ? `<span class="note">${this._esc(t.zero)}</span>`
        : young
          ? `<span class="note">${this._esc(t.days_data(Math.max(1, days)))}</span>`
          : "";
      const label = `${d.rank}. ${d.name}: ${this._money(value, currency)} ${t["per_" + p]}, ${this._pct(d.share || 0)} ${t.share}`;
      return `
        <li>
          <button type="button" class="row${isZero ? " zero" : ""}" data-entity="${this._esc(d.entity_id || "")}"
            aria-label="${this._esc(label)}">
            <span class="rank">${d.rank}</span>
            <span class="main">
              <span class="line">
                <span class="name">${this._esc(d.name)}</span>
                <span class="amount">${this._money(value, currency)}</span>
              </span>
              <span class="bar" aria-hidden="true"><span style="width:${width}%"></span></span>
              <span class="line sub">
                ${note || "<span></span>"}
                <span class="share">${isZero ? "" : this._pct(d.share || 0)}</span>
              </span>
            </span>
          </button>
        </li>`;
    }).join("");

    const more = ordered.length > rows
      ? `<button type="button" class="more" data-more>${this._esc(
          this._expanded ? t.show_less : t.show_more(hidden)
        )}</button>`
      : "";

    const price = `${this._price(a.price_per_kwh || 0, currency)}${
      a.price_source && a.price_source !== "fixed" ? ` (${t.dynamic})` : ""
    }`;

    return `
      <div class="summary">
        <div>
          <div class="total">${this._money(total, currency)}</div>
          <div class="total-label">${this._esc(t.total)} · ${this._esc(t["per_" + p])}</div>
        </div>
        <div class="segs" role="radiogroup" aria-label="${this._esc(t.period_group)}">${toggle}</div>
      </div>
      <ol class="list">${list}</ol>
      ${more}
      <div class="foot">
        <span>${this._esc(t.basis(a.window_days || 7, price))}</span>
        <a href="${CALC_LINK}" target="_blank" rel="noopener">${this._esc(t.more_calcs)}</a>
      </div>`;
  }

  _bind(entityId) {
    const root = this.shadowRoot;
    root.querySelectorAll("[data-period]").forEach((el) =>
      el.addEventListener("click", () => {
        this._period = el.dataset.period;
        this._render(true);
        root.querySelector(`[data-period="${this._period}"]`)?.focus();
      })
    );
    root.querySelector("[data-more]")?.addEventListener("click", () => {
      this._expanded = !this._expanded;
      this._render(true);
      root.querySelector("[data-more]")?.focus();
    });
    root.querySelectorAll("[data-entity]").forEach((el) =>
      el.addEventListener("click", () => {
        const id = el.dataset.entity || entityId;
        if (!id) return;
        this.dispatchEvent(new CustomEvent("hass-more-info", {
          detail: { entityId: id }, bubbles: true, composed: true,
        }));
      })
    );
    root.querySelectorAll("[data-nav]").forEach((el) =>
      el.addEventListener("click", (ev) => {
        ev.preventDefault();
        history.pushState(null, "", el.dataset.nav);
        window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
      })
    );
    root.querySelector("[data-retry]")?.addEventListener("click", (ev) => {
      const btn = ev.currentTarget;
      btn.disabled = true;
      this._hass
        .callService("homeassistant", "update_entity", { entity_id: btn.dataset.retry })
        .finally(() => { btn.disabled = false; });
    });
  }
}

const STYLE = `
  :host { display: block; }
  ha-card { padding: 16px; }
  .head { display: flex; align-items: center; justify-content: space-between; }
  .title { margin: 0 0 12px; font-size: 1.25rem; font-weight: 500; line-height: 1.3;
    color: var(--primary-text-color); }
  .summary { display: flex; flex-wrap: wrap; align-items: flex-end; justify-content: space-between;
    gap: 12px; margin-bottom: 12px; }
  .total { font-size: 2rem; font-weight: 600; line-height: 1.1; color: var(--primary-text-color);
    font-variant-numeric: tabular-nums; }
  .total-label { font-size: 0.875rem; color: var(--secondary-text-color); margin-top: 2px; }
  .segs { display: inline-flex; border: 1px solid var(--divider-color); border-radius: 999px;
    overflow: hidden; }
  .seg { min-height: 44px; min-width: 44px; padding: 0 14px; border: 0; margin: 0;
    background: transparent; color: var(--primary-text-color); font: inherit; font-size: 0.875rem;
    cursor: pointer; }
  .seg + .seg { border-left: 1px solid var(--divider-color); }
  .seg[aria-checked="true"] { background: var(--primary-color); color: var(--text-primary-color, #fff);
    font-weight: 600; }
  .list { list-style: none; margin: 0; padding: 0; }
  .row { display: flex; gap: 12px; width: 100%; min-height: 44px; padding: 10px 4px; border: 0;
    border-top: 1px solid var(--divider-color); background: transparent; color: inherit; font: inherit;
    text-align: left; cursor: pointer; border-radius: 0; }
  li:first-child .row { border-top: 0; }
  .row:active { background: var(--secondary-background-color); }
  .rank { flex: 0 0 1.75rem; height: 1.75rem; border-radius: 50%; display: grid; place-items: center;
    background: var(--secondary-background-color); color: var(--primary-text-color);
    font-size: 0.875rem; font-weight: 600; }
  .main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
  .line { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; }
  .name { color: var(--primary-text-color); overflow-wrap: anywhere; }
  .amount { font-weight: 600; white-space: nowrap; font-variant-numeric: tabular-nums;
    color: var(--primary-text-color); }
  .sub { font-size: 0.8125rem; color: var(--secondary-text-color); }
  .share { white-space: nowrap; font-variant-numeric: tabular-nums; }
  .bar { display: block; height: 6px; border-radius: 3px; background: var(--divider-color); overflow: hidden; }
  .bar > span { display: block; height: 100%; border-radius: 3px; background: var(--primary-color); }
  .zero .name, .zero .amount { color: var(--secondary-text-color); }
  .more { display: block; width: 100%; min-height: 44px; margin-top: 4px; border: 0; background: transparent;
    color: var(--primary-color); font: inherit; font-weight: 500; cursor: pointer; border-radius: 8px; }
  .more:active { background: var(--secondary-background-color); }
  .foot { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px 12px; margin-top: 12px;
    padding-top: 12px; border-top: 1px solid var(--divider-color); font-size: 0.75rem;
    color: var(--secondary-text-color); }
  .foot a { color: var(--secondary-text-color); text-decoration: underline; text-underline-offset: 2px;
    min-height: 24px; display: inline-flex; align-items: center; }
  .empty { padding: 8px 0 4px; color: var(--primary-text-color); }
  .empty p { margin: 0 0 12px; line-height: 1.45; }
  .btn { display: inline-flex; align-items: center; min-height: 44px; padding: 0 18px; border-radius: 999px;
    border: 0; background: var(--primary-color); color: var(--text-primary-color, #fff); font: inherit;
    font-weight: 500; text-decoration: none; cursor: pointer; }
  .btn:active { opacity: 0.8; }
  .btn[disabled] { opacity: 0.6; cursor: progress; }
  button:focus-visible, a:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  @media (hover: hover) {
    .row:hover { background: var(--secondary-background-color); }
    .seg:not([aria-checked="true"]):hover { background: var(--secondary-background-color); }
  }
  @media (prefers-reduced-motion: no-preference) {
    .bar > span { transition: width 0.3s ease; }
  }
`;

if (!customElements.get("power-hog-finder-card")) {
  customElements.define("power-hog-finder-card", PowerHogFinderCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "power-hog-finder-card",
    name: "Power Hog Finder",
    description: "Ranks your devices by electricity cost per day, month or year.",
    preview: true,
    documentationURL: "https://github.com/Cangos655/power-hog-finder",
  });
  console.info(`%c POWER-HOG-FINDER-CARD %c ${CARD_VERSION} `,
    "color:#fff;background:#6d28d9;font-weight:700", "color:#6d28d9");
}
